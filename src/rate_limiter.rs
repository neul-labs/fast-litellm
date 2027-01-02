use dashmap::DashMap;
/// Rate limiting functionality
use std::collections::HashMap;
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::RwLock;
use std::time::{SystemTime, UNIX_EPOCH};

#[derive(Debug, Clone)]
pub struct RateLimitConfig {
    pub requests_per_second: u64,
    pub requests_per_minute: u64,
    pub requests_per_hour: u64,
    pub burst_size: u64,
}

impl Default for RateLimitConfig {
    fn default() -> Self {
        Self {
            requests_per_second: 10,
            requests_per_minute: 600,
            requests_per_hour: 10000,
            burst_size: 20,
        }
    }
}

#[derive(Debug)]
pub struct TokenBucket {
    tokens: AtomicU64,
    last_refill: AtomicU64,
    capacity: u64,
    refill_rate: u64, // tokens per second
}

impl TokenBucket {
    pub fn new(capacity: u64, refill_rate: u64) -> Self {
        let now = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .unwrap_or_default()
            .as_millis() as u64;

        Self {
            tokens: AtomicU64::new(capacity),
            last_refill: AtomicU64::new(now),
            capacity,
            refill_rate,
        }
    }

    pub fn try_consume(&self, tokens: u64) -> bool {
        self.try_consume_at(current_time_ms(), tokens)
    }

    /// Tokens earned over `time_passed` ms, and the ms those tokens used up.
    ///
    /// Time that does not add up to a whole token is not used, so the caller
    /// keeps it for the next refill instead of dropping it.
    fn refill(&self, time_passed: u64) -> (u64, u64) {
        if self.refill_rate == 0 {
            return (0, 0);
        }
        let rate = u128::from(self.refill_rate);
        let tokens_to_add = u128::from(time_passed) * rate / 1000;
        // Rounded up to whole ms so the bucket never refills faster than
        // refill_rate; it is at most time_passed because tokens_to_add was
        // rounded down.
        let time_used = (tokens_to_add * 1000).div_ceil(rate);
        (
            u64::try_from(tokens_to_add).unwrap_or(u64::MAX),
            u64::try_from(time_used).unwrap_or(time_passed),
        )
    }

    fn try_consume_at(&self, now: u64, tokens: u64) -> bool {
        loop {
            let current_tokens = self.tokens.load(Ordering::Relaxed);
            let last_refill = self.last_refill.load(Ordering::Relaxed);
            let time_passed = now.saturating_sub(last_refill);

            let (tokens_to_add, time_used) = self.refill(time_passed);

            let available = current_tokens.saturating_add(tokens_to_add);
            if available < tokens {
                return false;
            }

            let new_tokens = std::cmp::min(available - tokens, self.capacity);

            // Atomic compare-exchange to prevent TOCTOU race
            match self.tokens.compare_exchange_weak(
                current_tokens,
                new_tokens,
                Ordering::AcqRel,
                Ordering::Acquire,
            ) {
                Ok(_) => {
                    // Successfully consumed tokens. Advance last_refill only by
                    // the time the added tokens used, keeping the remainder.
                    if tokens_to_add > 0 {
                        self.last_refill
                            .store(last_refill.saturating_add(time_used), Ordering::Relaxed);
                    }
                    return true;
                }
                Err(_) => {
                    // Another thread modified tokens, retry
                    std::hint::spin_loop();
                }
            }
        }
    }

    /// Put back tokens taken for a request that was then rejected.
    fn refund(&self, tokens: u64) {
        let mut current = self.tokens.load(Ordering::Relaxed);
        loop {
            let refunded = current.saturating_add(tokens).min(self.capacity);
            match self.tokens.compare_exchange_weak(
                current,
                refunded,
                Ordering::AcqRel,
                Ordering::Relaxed,
            ) {
                Ok(_) => return,
                Err(actual) => current = actual,
            }
        }
    }

    pub fn available_tokens(&self) -> u64 {
        self.available_tokens_at(current_time_ms())
    }

    fn available_tokens_at(&self, now: u64) -> u64 {
        let current_tokens = self.tokens.load(Ordering::Relaxed);
        let last_refill = self.last_refill.load(Ordering::Relaxed);
        let (tokens_to_add, _) = self.refill(now.saturating_sub(last_refill));

        if tokens_to_add > 0 {
            std::cmp::min(current_tokens.saturating_add(tokens_to_add), self.capacity)
        } else {
            current_tokens
        }
    }

    /// Milliseconds until `tokens` are available at `now`, or `None` if
    /// `refill_rate == 0` and the bucket cannot earn more tokens.
    fn retry_after_ms_at(&self, now: u64, tokens: u64) -> Option<u64> {
        let current_tokens = self.tokens.load(Ordering::Relaxed);
        let last_refill = self.last_refill.load(Ordering::Relaxed);
        let time_passed = now.saturating_sub(last_refill);
        let (tokens_to_add, _) = self.refill(time_passed);

        if current_tokens.saturating_add(tokens_to_add) >= tokens {
            return Some(0);
        }
        if self.refill_rate == 0 {
            return None;
        }

        let needed = tokens.saturating_sub(current_tokens);
        let total_ms = (u128::from(needed) * 1000).div_ceil(u128::from(self.refill_rate));
        let wait_ms = total_ms.saturating_sub(u128::from(time_passed));
        Some(u64::try_from(wait_ms).unwrap_or(u64::MAX))
    }
}

fn current_time_ms() -> u64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap_or_default()
        .as_millis() as u64
}

#[derive(Debug, Default)]
struct WindowCounts {
    window: u64,
    previous: u64,
    current: AtomicU64,
}

impl WindowCounts {
    fn try_increment(&self, limit: u64) -> Option<u64> {
        // The guard pins the window and previous count. Only the current
        // count can change between CAS retries, with no other data to publish.
        let capacity = limit - self.previous;
        let mut count = self.current.load(Ordering::Relaxed);
        while count < capacity {
            match self.current.compare_exchange_weak(
                count,
                count + 1,
                Ordering::Relaxed,
                Ordering::Relaxed,
            ) {
                Ok(_) => return Some(self.window),
                Err(actual) => count = actual,
            }
        }
        None
    }
}

#[derive(Debug)]
pub struct SlidingWindowCounter {
    counts: RwLock<WindowCounts>,
    window_size_ms: u64,
    limit: u64,
}

impl SlidingWindowCounter {
    pub fn new(window_size_ms: u64, limit: u64) -> Self {
        Self {
            counts: RwLock::default(),
            window_size_ms,
            limit,
        }
    }

    /// Count a request. Returns the window it was counted in, or `None` if the
    /// limit is reached.
    pub fn try_increment(&self) -> Option<u64> {
        self.try_increment_at(current_time_ms())
    }

    fn try_increment_at(&self, now: u64) -> Option<u64> {
        let window = now / self.window_size_ms;
        {
            let counts = self.counts.read().unwrap();
            // A delayed caller must not reopen an older window.
            if window <= counts.window {
                return counts.try_increment(self.limit);
            }
        }

        let mut counts = self.counts.write().unwrap();
        // Another caller may have advanced the window while we waited.
        if window > counts.window {
            counts.previous = if window - counts.window == 1 {
                *counts.current.get_mut()
            } else {
                0
            };
            *counts.current.get_mut() = 0;
            counts.window = window;
        }
        counts.try_increment(self.limit)
    }

    /// Undo a `try_increment` that counted a request in `window`.
    fn undo_increment(&self, window: u64) {
        let mut counts = self.counts.write().unwrap();
        let count = match counts.window.checked_sub(window) {
            Some(0) => counts.current.get_mut(),
            Some(1) => &mut counts.previous,
            _ => return,
        };
        *count = count.saturating_sub(1);
    }

    pub fn get_remaining(&self) -> u64 {
        self.get_remaining_at(current_time_ms())
    }

    fn get_remaining_at(&self, now: u64) -> u64 {
        let window = now / self.window_size_ms;
        let counts = self.counts.read().unwrap();
        let current = counts.current.load(Ordering::Relaxed);
        let used = match window.saturating_sub(counts.window) {
            0 => current + counts.previous,
            1 => current,
            _ => 0,
        };
        self.limit.saturating_sub(used)
    }

    /// Milliseconds remaining until the current window ends at `now`.
    fn retry_after_ms_at(&self, now: u64) -> u64 {
        self.window_size_ms - (now % self.window_size_ms)
    }
}

const DEFAULT_MAX_IDLE_MS: u64 = 3_600_000;
const AUTO_CLEANUP_INTERVAL: u64 = 1024;

pub struct RateLimiter {
    token_buckets: DashMap<String, TokenBucket>,
    minute_counters: DashMap<String, SlidingWindowCounter>,
    hour_counters: DashMap<String, SlidingWindowCounter>,
    configs: DashMap<String, RateLimitConfig>,
    last_seen: DashMap<String, AtomicU64>,
    check_count: AtomicU64,
    default_config: RateLimitConfig,
}

impl Default for RateLimiter {
    fn default() -> Self {
        Self::new()
    }
}

impl RateLimiter {
    pub fn new() -> Self {
        Self::with_default_config(RateLimitConfig::default())
    }

    pub fn with_default_config(default_config: RateLimitConfig) -> Self {
        Self {
            token_buckets: DashMap::new(),
            minute_counters: DashMap::new(),
            hour_counters: DashMap::new(),
            configs: DashMap::new(),
            last_seen: DashMap::new(),
            check_count: AtomicU64::new(0),
            default_config,
        }
    }

    pub fn set_config(&self, key: &str, config: RateLimitConfig) {
        // Lock configs first. Checks hold a read guard for the entire request,
        // so replacing or removing a key cannot split a check across two buckets.
        let entry = self.configs.entry(key.to_owned());
        self.reset_counters_at(key, &config, current_time_ms());
        entry.insert(config);
    }

    fn reset_counters_at(&self, key: &str, config: &RateLimitConfig, now: u64) {
        // Create token bucket for burst control
        let bucket = TokenBucket::new(config.burst_size, config.requests_per_second);
        self.token_buckets.insert(key.to_string(), bucket);

        // Create sliding window counters
        let minute_counter = SlidingWindowCounter::new(60000, config.requests_per_minute); // 1 minute
        let hour_counter = SlidingWindowCounter::new(3600000, config.requests_per_hour); // 1 hour

        self.minute_counters.insert(key.to_string(), minute_counter);
        self.hour_counters.insert(key.to_string(), hour_counter);
        self.last_seen.insert(key.to_string(), AtomicU64::new(now));
    }

    pub fn check_rate_limit(&self, key: &str) -> RateLimitResult {
        self.check_rate_limit_at(key, current_time_ms())
    }

    fn check_rate_limit_at(&self, key: &str, now: u64) -> RateLimitResult {
        let count = self
            .check_count
            .fetch_add(1, Ordering::Relaxed)
            .wrapping_add(1);
        if count % AUTO_CLEANUP_INTERVAL == 0 {
            self.cleanup_idle_at(DEFAULT_MAX_IDLE_MS, now);
        }

        // Keep the guard through the checks and any refunds. On a miss only
        // the first caller creates counters, even if several saw the miss.
        let _config = match self.configs.get(key) {
            Some(config) => config,
            None => self
                .configs
                .entry(key.to_owned())
                .or_insert_with(|| {
                    self.reset_counters_at(key, &self.default_config, now);
                    self.default_config.clone()
                })
                .downgrade(),
        };
        if let Some(last_seen) = self.last_seen.get(key) {
            last_seen.fetch_max(now, Ordering::Relaxed);
        }

        // Check token bucket (for burst and per-second limits)
        if let Some(bucket) = self.token_buckets.get(key) {
            if !bucket.try_consume_at(now, 1) {
                // Keep the previous 1 s hint for configs that never refill, and
                // avoid returning 0 ms on rejection if another thread refunded a token.
                let retry_after_ms = bucket
                    .retry_after_ms_at(now, 1)
                    .map(|ms| ms.max(1))
                    .unwrap_or(1000);
                return RateLimitResult {
                    allowed: false,
                    reason: "Rate limit exceeded (requests per second)".to_string(),
                    retry_after_ms: Some(retry_after_ms),
                    remaining_requests: bucket.available_tokens_at(now),
                };
            }
        }

        // Check minute limit
        let mut minute_window = None;
        if let Some(minute_counter) = self.minute_counters.get(key) {
            minute_window = minute_counter.try_increment_at(now);
            if minute_window.is_none() {
                self.refund_token(key);
                return RateLimitResult {
                    allowed: false,
                    reason: "Rate limit exceeded (requests per minute)".to_string(),
                    retry_after_ms: Some(minute_counter.retry_after_ms_at(now)),
                    remaining_requests: minute_counter.get_remaining_at(now),
                };
            }
        }

        // Check hour limit
        if let Some(hour_counter) = self.hour_counters.get(key) {
            if hour_counter.try_increment_at(now).is_none() {
                self.refund_token(key);
                if let (Some(window), Some(minute_counter)) =
                    (minute_window, self.minute_counters.get(key))
                {
                    minute_counter.undo_increment(window);
                }
                return RateLimitResult {
                    allowed: false,
                    reason: "Rate limit exceeded (requests per hour)".to_string(),
                    retry_after_ms: Some(hour_counter.retry_after_ms_at(now)),
                    remaining_requests: hour_counter.get_remaining_at(now),
                };
            }
        }

        RateLimitResult {
            allowed: true,
            reason: "Request allowed".to_string(),
            retry_after_ms: None,
            remaining_requests: self.get_remaining_requests_at(key, now),
        }
    }

    fn refund_token(&self, key: &str) {
        if let Some(bucket) = self.token_buckets.get(key) {
            bucket.refund(1);
        }
    }

    pub fn get_remaining_requests(&self, key: &str) -> u64 {
        self.get_remaining_requests_at(key, current_time_ms())
    }

    fn get_remaining_requests_at(&self, key: &str, now: u64) -> u64 {
        let bucket_remaining = self
            .token_buckets
            .get(key)
            .map(|b| b.available_tokens_at(now))
            .unwrap_or(0);

        let minute_remaining = self
            .minute_counters
            .get(key)
            .map(|c| c.get_remaining_at(now))
            .unwrap_or(0);

        let hour_remaining = self
            .hour_counters
            .get(key)
            .map(|c| c.get_remaining_at(now))
            .unwrap_or(0);

        std::cmp::min(
            std::cmp::min(bucket_remaining, minute_remaining),
            hour_remaining,
        )
    }

    pub fn get_stats(&self) -> HashMap<String, serde_json::Value> {
        let mut stats = HashMap::new();

        for entry in self.configs.iter() {
            let key = entry.key();
            let config = entry.value();

            let remaining = self.get_remaining_requests(key);

            let key_stats = serde_json::json!({
                "config": {
                    "requests_per_second": config.requests_per_second,
                    "requests_per_minute": config.requests_per_minute,
                    "requests_per_hour": config.requests_per_hour,
                    "burst_size": config.burst_size
                },
                "remaining_requests": remaining,
                "bucket_tokens": self.token_buckets.get(key).map(|b| b.available_tokens()).unwrap_or(0),
                "minute_remaining": self.minute_counters.get(key).map(|c| c.get_remaining()).unwrap_or(0),
                "hour_remaining": self.hour_counters.get(key).map(|c| c.get_remaining()).unwrap_or(0)
            });

            stats.insert(key.clone(), key_stats);
        }

        stats
    }

    pub fn remove_key(&self, key: &str) -> bool {
        self.remove_if_idle_at(key, 0, 0)
    }

    fn remove_if_idle_at(&self, key: &str, max_idle_ms: u64, now: u64) -> bool {
        // remove_if holds the write lock while we recheck the timestamp and
        // clear the counters. It removes the config last, before unlocking.
        self.configs
            .remove_if(key, |_, _| {
                if max_idle_ms > 0 {
                    let Some(ts) = self.last_seen.get(key) else {
                        return false;
                    };
                    if now.saturating_sub(ts.load(Ordering::Relaxed)) <= max_idle_ms {
                        return false;
                    }
                }
                self.token_buckets.remove(key);
                self.minute_counters.remove(key);
                self.hour_counters.remove(key);
                self.last_seen.remove(key);
                true
            })
            .is_some()
    }

    pub fn cleanup_idle(&self, max_idle_ms: u64) -> usize {
        self.cleanup_idle_at(max_idle_ms, current_time_ms())
    }

    fn cleanup_idle_at(&self, max_idle_ms: u64, now: u64) -> usize {
        // Collect candidate keys first so we never mutate DashMaps while holding iter shard locks.
        let stale_keys: Vec<String> = self
            .last_seen
            .iter()
            .filter(|entry| {
                let ts = entry.value().load(Ordering::Relaxed);
                max_idle_ms == 0 || now.saturating_sub(ts) > max_idle_ms
            })
            .map(|entry| entry.key().clone())
            .collect();

        stale_keys
            .iter()
            .filter(|key| self.remove_if_idle_at(key, max_idle_ms, now))
            .count()
    }
}

#[derive(Debug, Clone)]
pub struct RateLimitResult {
    pub allowed: bool,
    pub reason: String,
    pub retry_after_ms: Option<u64>,
    pub remaining_requests: u64,
}

// Global rate limiter
lazy_static::lazy_static! {
    static ref RATE_LIMITER: RateLimiter = RateLimiter::new();
}

pub fn check_rate_limit(key: &str) -> RateLimitResult {
    RATE_LIMITER.check_rate_limit(key)
}

pub fn set_rate_limit_config(key: &str, config: RateLimitConfig) {
    RATE_LIMITER.set_config(key, config);
}

pub fn get_remaining_requests(key: &str) -> u64 {
    RATE_LIMITER.get_remaining_requests(key)
}

pub fn get_rate_limit_stats() -> HashMap<String, serde_json::Value> {
    RATE_LIMITER.get_stats()
}

pub fn remove_rate_limit_key(key: &str) -> bool {
    RATE_LIMITER.remove_key(key)
}

pub fn cleanup_idle_rate_limits(max_idle_ms: u64) -> usize {
    RATE_LIMITER.cleanup_idle(max_idle_ms)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn empty_bucket(capacity: u64, refill_rate: u64) -> TokenBucket {
        let bucket = TokenBucket::new(capacity, refill_rate);
        bucket.tokens.store(0, Ordering::Relaxed);
        bucket.last_refill.store(0, Ordering::Relaxed);
        bucket
    }

    #[test]
    fn sub_second_remainder_carries_over() {
        // 10 tokens/s, one request every 1.5 s: after 6 s the bucket has
        // earned 60 tokens, not 4 * 10 = 40.
        let bucket = empty_bucket(1_000, 10);
        for now in [1_500, 3_000, 4_500, 6_000] {
            assert!(bucket.try_consume_at(now, 1));
        }
        assert_eq!(bucket.available_tokens_at(6_000), 60 - 4);
    }

    #[test]
    fn partial_second_polls_still_refill() {
        // 4 tokens/s, polled every 300 ms. Each poll is under a second after
        // the previous refill, which used to add nothing; now every poll
        // gets a token and the 3 s total of 12 tokens is kept.
        let bucket = empty_bucket(1_000, 4);
        for now in (300..=3_000).step_by(300) {
            assert!(bucket.try_consume_at(now, 1), "no token at {now} ms");
        }
        assert_eq!(bucket.available_tokens_at(3_000), 12 - 10);
    }

    #[test]
    fn available_tokens_counts_partial_seconds() {
        let bucket = empty_bucket(1_000, 10);
        assert_eq!(bucket.available_tokens_at(450), 4);
        assert_eq!(bucket.available_tokens_at(999), 9);
    }

    #[test]
    fn available_tokens_is_capped_at_capacity() {
        let bucket = empty_bucket(5, 10);
        assert_eq!(bucket.available_tokens_at(60_000), 5);
    }

    #[test]
    fn zero_refill_rate_never_refills() {
        let bucket = empty_bucket(5, 0);
        assert!(!bucket.try_consume_at(10_000, 1));
        assert_eq!(bucket.available_tokens_at(10_000), 0);
    }

    fn limiter(requests_per_minute: u64, requests_per_hour: u64) -> RateLimiter {
        let limiter = RateLimiter::new();
        // A refill rate of 0 keeps the bucket count independent of the clock.
        limiter.set_config(
            "key",
            RateLimitConfig {
                requests_per_second: 0,
                requests_per_minute,
                requests_per_hour,
                burst_size: 100,
            },
        );
        limiter
    }

    fn bucket_tokens(limiter: &RateLimiter) -> u64 {
        limiter.token_buckets.get("key").unwrap().available_tokens()
    }

    #[test]
    fn minute_rejection_keeps_the_burst_tokens() {
        let limiter = limiter(2, 1_000);
        for _ in 0..2 {
            assert!(limiter.check_rate_limit("key").allowed);
        }
        for _ in 0..10 {
            let result = limiter.check_rate_limit("key");
            assert!(!result.allowed);
            assert!(result.reason.contains("per minute"));
        }
        assert_eq!(bucket_tokens(&limiter), 98);
        let hour_remaining = limiter.hour_counters.get("key").unwrap().get_remaining();
        assert_eq!(hour_remaining, 998);
    }

    #[test]
    fn hour_rejection_keeps_the_burst_tokens_and_minute_count() {
        let limiter = limiter(50, 2);
        for _ in 0..2 {
            assert!(limiter.check_rate_limit("key").allowed);
        }
        for _ in 0..10 {
            let result = limiter.check_rate_limit("key");
            assert!(!result.allowed);
            assert!(result.reason.contains("per hour"));
        }
        assert_eq!(bucket_tokens(&limiter), 98);
        let minute_remaining = limiter.minute_counters.get("key").unwrap().get_remaining();
        assert_eq!(minute_remaining, 48);
    }

    #[test]
    fn refund_does_not_exceed_capacity() {
        let bucket = TokenBucket::new(5, 0);
        assert!(bucket.try_consume(1));
        bucket.refund(3);
        assert_eq!(bucket.available_tokens(), 5);
    }

    #[test]
    fn token_bucket_retry_after_tracks_partial_refill() {
        // 4 tokens/s = 250 ms per token.
        let bucket = empty_bucket(2, 4);
        assert_eq!(bucket.retry_after_ms_at(0, 1), Some(250));
        assert_eq!(bucket.retry_after_ms_at(100, 1), Some(150));
        assert_eq!(bucket.retry_after_ms_at(249, 1), Some(1));
        assert_eq!(bucket.retry_after_ms_at(250, 1), Some(0));

        // Consuming at 300 ms keeps the 50 ms remainder, so the next token
        // is ready 200 ms later rather than a full 250 ms.
        assert!(bucket.try_consume_at(300, 1));
        assert_eq!(bucket.retry_after_ms_at(300, 1), Some(200));
        assert!(!bucket.try_consume_at(499, 1));
        assert_eq!(bucket.retry_after_ms_at(499, 1), Some(1));
        assert!(bucket.try_consume_at(500, 1));
    }

    #[test]
    fn token_bucket_retry_after_rounds_up_and_handles_zero_refill() {
        // 3 tokens/s: 333 ms yields 0 tokens, 334 ms yields 1 token.
        let bucket = empty_bucket(2, 3);
        assert_eq!(bucket.retry_after_ms_at(0, 1), Some(334));
        assert!(!bucket.try_consume_at(333, 1));
        assert_eq!(bucket.retry_after_ms_at(333, 1), Some(1));
        assert!(bucket.try_consume_at(334, 1));

        // Matches try_consume_at, which does not cap accumulated refill at capacity.
        let multi = empty_bucket(2, 3);
        assert_eq!(multi.retry_after_ms_at(0, 3), Some(1_000));
        assert!(multi.try_consume_at(1_000, 3));

        // Zero refill rate can never accumulate more tokens.
        assert_eq!(empty_bucket(1, 0).retry_after_ms_at(0, 1), None);
    }

    #[test]
    fn check_rate_limit_at_reports_token_bucket_retry_after() {
        let limiter = RateLimiter::new();
        limiter.set_config(
            "key",
            RateLimitConfig {
                requests_per_second: 10,
                requests_per_minute: 100,
                requests_per_hour: 1_000,
                burst_size: 1,
            },
        );
        limiter
            .token_buckets
            .get("key")
            .unwrap()
            .last_refill
            .store(1_000, Ordering::Relaxed);

        assert!(limiter.check_rate_limit_at("key", 1_000).allowed);

        let r1 = limiter.check_rate_limit_at("key", 1_000);
        assert!(!r1.allowed);
        assert_eq!(r1.retry_after_ms, Some(100));
        assert!(r1.retry_after_ms.unwrap() <= 1_000);

        let r2 = limiter.check_rate_limit_at("key", 1_065);
        assert!(!r2.allowed);
        assert_eq!(r2.retry_after_ms, Some(35));
        assert!(r2.retry_after_ms.unwrap() < r1.retry_after_ms.unwrap());

        assert!(limiter.check_rate_limit_at("key", 1_100).allowed);

        // Zero refill rate keeps the existing 1 s fallback hint.
        let static_limiter = limiter_with_zero_refill(0);
        assert_eq!(
            static_limiter
                .check_rate_limit_at("key", 1_000)
                .retry_after_ms,
            Some(1_000)
        );
    }

    fn limiter_with_zero_refill(burst_size: u64) -> RateLimiter {
        let limiter = RateLimiter::new();
        limiter.set_config(
            "key",
            RateLimitConfig {
                requests_per_second: 0,
                requests_per_minute: 100,
                requests_per_hour: 1_000,
                burst_size,
            },
        );
        limiter
    }

    #[test]
    fn check_rate_limit_at_reports_minute_retry_after() {
        let limiter = limiter(2, 1_000);
        // Fill window 1 (60_000..120_000).
        assert!(limiter.check_rate_limit_at("key", 60_000).allowed);
        assert!(limiter.check_rate_limit_at("key", 90_000).allowed);

        // In window 2 (120_000..180_000), the retry hint counts down to 180_000.
        let r1 = limiter.check_rate_limit_at("key", 120_000);
        assert!(!r1.allowed);
        assert_eq!(r1.retry_after_ms, Some(60_000));

        let r2 = limiter.check_rate_limit_at("key", 150_000);
        assert!(!r2.allowed);
        assert_eq!(r2.retry_after_ms, Some(30_000));

        let r3 = limiter.check_rate_limit_at("key", 179_999);
        assert!(!r3.allowed);
        assert_eq!(r3.retry_after_ms, Some(1));
        assert!(r3.retry_after_ms.unwrap() < r2.retry_after_ms.unwrap());
        assert!(r2.retry_after_ms.unwrap() < r1.retry_after_ms.unwrap());

        assert!(limiter.check_rate_limit_at("key", 180_000).allowed);
    }

    #[test]
    fn check_rate_limit_at_reports_hour_retry_after() {
        let limiter = limiter(50, 2);
        // Fill window 1 (3_600_000..7_200_000).
        assert!(limiter.check_rate_limit_at("key", 3_600_000).allowed);
        assert!(limiter.check_rate_limit_at("key", 5_000_000).allowed);

        // In window 2 (7_200_000..10_800_000), the retry hint counts down to 10_800_000.
        let r1 = limiter.check_rate_limit_at("key", 7_200_000);
        assert!(!r1.allowed);
        assert_eq!(r1.retry_after_ms, Some(3_600_000));

        let r2 = limiter.check_rate_limit_at("key", 9_000_000);
        assert!(!r2.allowed);
        assert_eq!(r2.retry_after_ms, Some(1_800_000));

        let r3 = limiter.check_rate_limit_at("key", 10_799_999);
        assert!(!r3.allowed);
        assert_eq!(r3.retry_after_ms, Some(1));
        assert!(r3.retry_after_ms.unwrap() < r2.retry_after_ms.unwrap());
        assert!(r2.retry_after_ms.unwrap() < r1.retry_after_ms.unwrap());

        assert!(limiter.check_rate_limit_at("key", 10_800_000).allowed);
    }

    #[test]
    fn sliding_window_enforces_limit_under_contention() {
        const THREADS: usize = 16;
        // Keep every call in the same window, regardless of the wall clock.
        let counter = SlidingWindowCounter::new(u64::MAX, 500);
        let start = std::sync::Barrier::new(THREADS);
        let allowed = std::thread::scope(|scope| {
            let workers: Vec<_> = (0..THREADS)
                .map(|_| {
                    scope.spawn(|| {
                        start.wait();
                        (0..1_000)
                            .filter(|_| counter.try_increment().is_some())
                            .count()
                    })
                })
                .collect();
            workers
                .into_iter()
                .map(|w| w.join().unwrap())
                .sum::<usize>()
        });
        assert_eq!(allowed, 500);
        assert_eq!(counter.get_remaining(), 0);
    }

    #[test]
    fn sliding_window_shares_the_limit_across_rollover_and_refunds() {
        let counter = SlidingWindowCounter::new(1_000, 2);
        let first = counter.try_increment_at(999).unwrap();
        assert_eq!(counter.try_increment_at(1_000), Some(1));

        // A caller sampled the time before rollover but only now gets to run.
        assert_eq!(counter.try_increment_at(999), None);
        assert_eq!(counter.get_remaining_at(1_000), 0);

        counter.undo_increment(first);
        assert_eq!(counter.get_remaining_at(1_000), 1);
        // A delayed request that fits gets a receipt for the active window.
        assert_eq!(counter.try_increment_at(999), Some(1));
        assert_eq!(counter.try_increment_at(1_000), None);
        assert_eq!(counter.get_remaining_at(2_000), 0);
        assert_eq!(counter.get_remaining_at(3_000), 2);

        assert_eq!(counter.try_increment_at(3_000), Some(3));
        counter.undo_increment(1); // A late refund for an expired window.
        assert_eq!(counter.get_remaining_at(3_000), 1);
    }

    #[test]
    #[ignore = "manual timing: run in release mode with --ignored --nocapture"]
    fn time_sliding_window_try_increment() {
        const CALLS: u64 = 1_000_000;
        let mut samples = [0; 11];
        for elapsed in &mut samples {
            let counter = SlidingWindowCounter::new(60_000, CALLS + 1);
            assert!(counter.try_increment().is_some()); // Warm up the window.
            let start = std::time::Instant::now();
            for _ in 0..CALLS {
                assert!(std::hint::black_box(counter.try_increment()).is_some());
            }
            *elapsed = start.elapsed().as_nanos();
        }
        samples.sort_unstable();
        println!(
            "Median over {} runs of {CALLS} calls: {:.1} ns/call",
            samples.len(),
            samples[samples.len() / 2] as f64 / CALLS as f64
        );
    }

    #[test]
    fn sliding_window_handles_epoch_zero_without_underflow() {
        let counter = SlidingWindowCounter::new(60_000, 1);
        assert_eq!(counter.try_increment_at(0), Some(0));
        assert_eq!(counter.try_increment_at(0), None);
        assert_eq!(counter.retry_after_ms_at(0), 60_000);
        assert_eq!(counter.retry_after_ms_at(59_999), 1);
    }

    #[test]
    fn cleanup_idle_evicts_stale_keys_and_keeps_active_keys() {
        let limiter = RateLimiter::new();
        assert!(limiter.check_rate_limit_at("stale", 1_000).allowed);
        assert!(limiter.check_rate_limit_at("boundary", 4_000).allowed);
        assert!(limiter.check_rate_limit_at("active", 5_000).allowed);

        // At t = 5_000 with max_idle_ms = 1_000:
        // - "stale" idle = 4_000 > 1_000 -> evicted
        // - "boundary" idle = 1_000 (not > 1_000) -> kept
        // - "active" idle = 0 -> kept
        assert_eq!(limiter.cleanup_idle_at(1_000, 5_000), 1);

        assert!(!limiter.configs.contains_key("stale"));
        assert!(!limiter.token_buckets.contains_key("stale"));
        assert!(!limiter.minute_counters.contains_key("stale"));
        assert!(!limiter.hour_counters.contains_key("stale"));
        assert!(!limiter.last_seen.contains_key("stale"));

        assert!(limiter.configs.contains_key("boundary"));
        assert!(limiter.configs.contains_key("active"));
    }

    #[test]
    fn cleanup_skips_a_key_refreshed_after_the_idle_scan() {
        let limiter = RateLimiter::new();
        assert!(limiter.check_rate_limit_at("key", 1_000).allowed);
        // The scan at 5_000 picked this key, then a request refreshed it.
        let refreshed = limiter.check_rate_limit_at("key", 5_001);
        assert!(refreshed.allowed);
        assert!(!limiter.remove_if_idle_at("key", 1_000, 5_000));
        let remaining = limiter.get_remaining_requests_at("key", 5_001);
        assert_eq!(remaining, refreshed.remaining_requests);
    }

    #[test]
    fn concurrent_cleanup_never_bypasses_a_zero_capacity_bucket() {
        let limiter = RateLimiter::with_default_config(RateLimitConfig {
            requests_per_second: 0,
            burst_size: 0,
            ..RateLimitConfig::default()
        });
        // Both the old and the recreated bucket must reject every request.
        // A check that skips the bucket during removal would incorrectly pass.
        assert!(!limiter.check_rate_limit_at("key", 1_000).allowed);
        let start = std::sync::Barrier::new(2);
        std::thread::scope(|scope| {
            scope.spawn(|| {
                start.wait();
                for _ in 0..512 {
                    limiter.cleanup_idle_at(0, 1_000);
                }
            });
            start.wait();
            for _ in 0..512 {
                assert!(!limiter.check_rate_limit_at("key", 1_000).allowed);
            }
        });
        assert!(!limiter.check_rate_limit_at("key", 1_000).allowed);
    }

    #[test]
    fn remove_key_clears_all_state_and_returns_presence() {
        let limiter = RateLimiter::new();
        assert!(limiter.check_rate_limit_at("user-1", 1_000).allowed);
        assert!(limiter.check_rate_limit_at("user-2", 1_000).allowed);

        assert!(limiter.remove_key("user-1"));
        assert!(!limiter.remove_key("user-1"));

        let stats = limiter.get_stats();
        assert!(!stats.contains_key("user-1"));
        assert!(stats.contains_key("user-2"));
        assert!(!limiter.last_seen.contains_key("user-1"));
    }

    #[test]
    fn opportunistic_cleanup_evicts_idle_keys_every_interval() {
        let limiter = RateLimiter::with_default_config(RateLimitConfig {
            requests_per_second: 10_000,
            requests_per_minute: 10_000,
            requests_per_hour: 10_000,
            burst_size: 10_000,
        });
        assert!(limiter.check_rate_limit_at("stale", 1_000).allowed);

        let later = 1_000 + DEFAULT_MAX_IDLE_MS + 1;
        // "stale" was check #1; checks #2..#1023 should not trigger cleanup yet.
        for _ in 0..(AUTO_CLEANUP_INTERVAL - 2) {
            assert!(limiter.check_rate_limit_at("active", later).allowed);
        }
        assert!(limiter.configs.contains_key("stale"));

        // Check #1024 triggers opportunistic cleanup.
        assert!(limiter.check_rate_limit_at("active", later).allowed);
        assert!(!limiter.configs.contains_key("stale"));
        assert!(limiter.configs.contains_key("active"));
    }

    #[test]
    fn cleanup_idle_zero_threshold_evicts_same_timestamp_keys() {
        let limiter = RateLimiter::new();
        assert!(limiter.check_rate_limit_at("k1", 10_000).allowed);
        assert!(limiter.check_rate_limit_at("k2", 10_000).allowed);

        assert_eq!(limiter.cleanup_idle_at(0, 10_000), 2);
        assert!(limiter.get_stats().is_empty());
        assert!(limiter.last_seen.is_empty());
    }
}
