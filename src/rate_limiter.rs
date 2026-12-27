use dashmap::DashMap;
/// Rate limiting functionality
use std::collections::HashMap;
use std::sync::atomic::{AtomicU64, Ordering};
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
}

fn current_time_ms() -> u64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap_or_default()
        .as_millis() as u64
}

#[derive(Debug)]
pub struct SlidingWindowCounter {
    windows: DashMap<u64, AtomicU64>, // timestamp_window -> count
    window_size_ms: u64,
    limit: u64,
}

impl SlidingWindowCounter {
    pub fn new(window_size_ms: u64, limit: u64) -> Self {
        Self {
            windows: DashMap::new(),
            window_size_ms,
            limit,
        }
    }

    /// Count a request. Returns the window it was counted in, or `None` if the
    /// limit is reached.
    pub fn try_increment(&self) -> Option<u64> {
        let now = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .unwrap_or_default()
            .as_millis() as u64;

        self.cleanup_old_windows(now);

        let current_window = now / self.window_size_ms;
        let current_count = self.get_current_count(current_window);

        if current_count < self.limit {
            let window_counter = self
                .windows
                .entry(current_window)
                .or_insert_with(|| AtomicU64::new(0));
            window_counter.fetch_add(1, Ordering::Relaxed);
            Some(current_window)
        } else {
            None
        }
    }

    /// Undo a `try_increment` that counted a request in `window`.
    fn undo_increment(&self, window: u64) {
        if let Some(mut count) = self.windows.get_mut(&window) {
            let count = count.get_mut();
            *count = count.saturating_sub(1);
        }
    }

    fn get_current_count(&self, current_window: u64) -> u64 {
        let mut total = 0;

        // Count requests in current and previous windows for smooth sliding
        for i in 0..=1 {
            if let Some(window) = self.windows.get(&(current_window - i)) {
                total += window.load(Ordering::Relaxed);
            }
        }

        total
    }

    fn cleanup_old_windows(&self, now: u64) {
        let current_window = now / self.window_size_ms;
        // Keep current and previous window, clean up everything older
        let cutoff_window = current_window.saturating_sub(1);

        // Only clean if we have accumulated many windows (prevent excessive cleanup)
        if self.windows.len() > self.limit as usize * 2 {
            self.windows.retain(|&window, _| window > cutoff_window);
        }
    }

    pub fn get_remaining(&self) -> u64 {
        let now = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .unwrap_or_default()
            .as_millis() as u64;

        let current_window = now / self.window_size_ms;
        let current_count = self.get_current_count(current_window);

        self.limit.saturating_sub(current_count)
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
        self.set_config_at(key, config, current_time_ms());
    }

    fn set_config_at(&self, key: &str, config: RateLimitConfig, now: u64) {
        // Create token bucket for burst control
        let bucket = TokenBucket::new(config.burst_size, config.requests_per_second);
        self.token_buckets.insert(key.to_string(), bucket);

        // Create sliding window counters
        let minute_counter = SlidingWindowCounter::new(60000, config.requests_per_minute); // 1 minute
        let hour_counter = SlidingWindowCounter::new(3600000, config.requests_per_hour); // 1 hour

        self.minute_counters.insert(key.to_string(), minute_counter);
        self.hour_counters.insert(key.to_string(), hour_counter);
        self.configs.insert(key.to_string(), config);
        self.last_seen.insert(key.to_string(), AtomicU64::new(now));
    }

    fn touch_at(&self, key: &str, now: u64) {
        if let Some(last_seen) = self.last_seen.get(key) {
            last_seen.fetch_max(now, Ordering::Relaxed);
        } else {
            self.last_seen
                .entry(key.to_string())
                .or_insert_with(|| AtomicU64::new(now))
                .fetch_max(now, Ordering::Relaxed);
        }
    }

    pub fn check_rate_limit(&self, key: &str) -> RateLimitResult {
        self.check_rate_limit_at(key, current_time_ms())
    }

    fn check_rate_limit_at(&self, key: &str, now: u64) -> RateLimitResult {
        let count = self.check_count.fetch_add(1, Ordering::Relaxed) + 1;
        if count % AUTO_CLEANUP_INTERVAL == 0 {
            self.cleanup_idle_at(DEFAULT_MAX_IDLE_MS, now);
        }

        // Ensure config exists
        if !self.configs.contains_key(key) {
            self.set_config_at(key, self.default_config.clone(), now);
        } else {
            self.touch_at(key, now);
        }

        // Check token bucket (for burst and per-second limits)
        if let Some(bucket) = self.token_buckets.get(key) {
            if !bucket.try_consume(1) {
                return RateLimitResult {
                    allowed: false,
                    reason: "Rate limit exceeded (requests per second)".to_string(),
                    retry_after_ms: Some(1000),
                    remaining_requests: bucket.available_tokens(),
                };
            }
        }

        // Check minute limit
        let mut minute_window = None;
        if let Some(minute_counter) = self.minute_counters.get(key) {
            minute_window = minute_counter.try_increment();
            if minute_window.is_none() {
                self.refund_token(key);
                return RateLimitResult {
                    allowed: false,
                    reason: "Rate limit exceeded (requests per minute)".to_string(),
                    retry_after_ms: Some(60000),
                    remaining_requests: minute_counter.get_remaining(),
                };
            }
        }

        // Check hour limit
        if let Some(hour_counter) = self.hour_counters.get(key) {
            if hour_counter.try_increment().is_none() {
                self.refund_token(key);
                if let (Some(window), Some(minute_counter)) =
                    (minute_window, self.minute_counters.get(key))
                {
                    minute_counter.undo_increment(window);
                }
                return RateLimitResult {
                    allowed: false,
                    reason: "Rate limit exceeded (requests per hour)".to_string(),
                    retry_after_ms: Some(3600000),
                    remaining_requests: hour_counter.get_remaining(),
                };
            }
        }

        RateLimitResult {
            allowed: true,
            reason: "Request allowed".to_string(),
            retry_after_ms: None,
            remaining_requests: self.get_remaining_requests(key),
        }
    }

    fn refund_token(&self, key: &str) {
        if let Some(bucket) = self.token_buckets.get(key) {
            bucket.refund(1);
        }
    }

    pub fn get_remaining_requests(&self, key: &str) -> u64 {
        let bucket_remaining = self
            .token_buckets
            .get(key)
            .map(|b| b.available_tokens())
            .unwrap_or(0);

        let minute_remaining = self
            .minute_counters
            .get(key)
            .map(|c| c.get_remaining())
            .unwrap_or(0);

        let hour_remaining = self
            .hour_counters
            .get(key)
            .map(|c| c.get_remaining())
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
        let removed_config = self.configs.remove(key).is_some();
        let removed_bucket = self.token_buckets.remove(key).is_some();
        let removed_minute = self.minute_counters.remove(key).is_some();
        let removed_hour = self.hour_counters.remove(key).is_some();
        let removed_seen = self.last_seen.remove(key).is_some();
        removed_config || removed_bucket || removed_minute || removed_hour || removed_seen
    }

    pub fn cleanup_idle(&self, max_idle_ms: u64) -> usize {
        self.cleanup_idle_at(max_idle_ms, current_time_ms())
    }

    fn cleanup_idle_at(&self, max_idle_ms: u64, now: u64) -> usize {
        // Collect candidate keys first so we never mutate DashMaps while holding iter shard locks.
        let stale_keys: Vec<String> = self
            .last_seen
            .iter()
            .filter_map(|entry| {
                let ts = entry.value().load(Ordering::Relaxed);
                if max_idle_ms == 0 || now.saturating_sub(ts) > max_idle_ms {
                    Some(entry.key().clone())
                } else {
                    None
                }
            })
            .collect();

        let mut removed = 0;
        for key in stale_keys {
            if max_idle_ms > 0 {
                let still_idle = self.last_seen.get(&key).is_some_and(|ts| {
                    now.saturating_sub(ts.load(Ordering::Relaxed)) > max_idle_ms
                });
                if !still_idle {
                    continue;
                }
            }
            if self.remove_key(&key) {
                removed += 1;
            }
        }
        removed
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
