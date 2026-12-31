/// Core routing and load balancing functionality
use dashmap::DashMap;
use std::collections::HashMap;

/// Weight of a new observation in the moving averages.
const ALPHA: f64 = 0.1;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Strategy {
    SimpleShuffle,
    LeastBusy,
    LatencyBased,
    CostBased,
}

impl Strategy {
    pub const NAMES: [&'static str; 4] = [
        "simple_shuffle",
        "least_busy",
        "latency_based",
        "cost_based",
    ];

    pub fn parse(name: &str) -> Option<Self> {
        match name {
            "simple_shuffle" => Some(Self::SimpleShuffle),
            "least_busy" => Some(Self::LeastBusy),
            "latency_based" => Some(Self::LatencyBased),
            "cost_based" => Some(Self::CostBased),
            _ => None,
        }
    }

    pub fn name(self) -> &'static str {
        match self {
            Self::SimpleShuffle => "simple_shuffle",
            Self::LeastBusy => "least_busy",
            Self::LatencyBased => "latency_based",
            Self::CostBased => "cost_based",
        }
    }
}

/// What is known about one deployment.
#[derive(Debug, Clone, Default)]
struct DeploymentMetrics {
    /// Finished requests, successful or not.
    requests: u64,
    success_rate: f64,
    /// Averages over successful requests, `None` until the first one.
    latency_ms: Option<f64>,
    cost_per_request: Option<f64>,
    active_requests: u32,
}

impl DeploymentMetrics {
    /// The value to minimize for `strategy`.
    ///
    /// A deployment without any request yet scores lowest, so it gets measured. One that
    /// has only failed scores highest: its latency and cost are unknown.
    fn score(&self, strategy: Strategy) -> f64 {
        let average = match strategy {
            Strategy::SimpleShuffle => return 0.0,
            Strategy::LeastBusy => return f64::from(self.active_requests),
            Strategy::LatencyBased => self.latency_ms,
            Strategy::CostBased => self.cost_per_request,
        };
        match average {
            Some(value) => value,
            None if self.requests == 0 => f64::NEG_INFINITY,
            None => f64::INFINITY,
        }
    }
}

fn moving_average(old: Option<f64>, new: f64) -> f64 {
    old.map_or(new, |old| ALPHA * new + (1.0 - ALPHA) * old)
}

/// Picks deployments by strategy, from metrics keyed by deployment ID.
pub struct AdvancedRouter {
    strategy: Strategy,
    metrics: DashMap<String, DeploymentMetrics>,
}

impl AdvancedRouter {
    pub fn new(strategy: Strategy) -> Self {
        Self {
            strategy,
            metrics: DashMap::new(),
        }
    }

    pub fn strategy(&self) -> Strategy {
        self.strategy
    }

    /// Index of the deployment to use, or `None` if `deployment_ids` is empty.
    /// Equally good deployments are picked from at random.
    pub fn select(&self, deployment_ids: &[String]) -> Option<usize> {
        let mut best = Vec::new();
        let mut best_score = f64::INFINITY;

        for (index, id) in deployment_ids.iter().enumerate() {
            let score = self.metrics.get(id).map_or_else(
                || DeploymentMetrics::default().score(self.strategy),
                |metrics| metrics.score(self.strategy),
            );
            if score < best_score {
                best_score = score;
                best.clear();
            }
            if score == best_score {
                best.push(index);
            }
        }

        if best.is_empty() {
            return None;
        }
        Some(best[rand::random_range(0..best.len())])
    }

    /// Record a finished request. A failed one only lowers the success rate: how fast or
    /// cheap a failure was says nothing about the deployment.
    pub fn update_metrics(&self, deployment_id: &str, latency_ms: f64, success: bool, cost: f64) {
        let mut metrics = self.metrics.entry(deployment_id.to_string()).or_default();

        let previous = (metrics.requests > 0).then_some(metrics.success_rate);
        metrics.success_rate = moving_average(previous, if success { 1.0 } else { 0.0 });
        metrics.requests += 1;
        if success {
            metrics.latency_ms = Some(moving_average(metrics.latency_ms, latency_ms));
            metrics.cost_per_request = Some(moving_average(metrics.cost_per_request, cost));
        }
    }

    pub fn increment_active(&self, deployment_id: &str) {
        let mut metrics = self.metrics.entry(deployment_id.to_string()).or_default();
        metrics.active_requests = metrics.active_requests.saturating_add(1);
    }

    pub fn decrement_active(&self, deployment_id: &str) {
        if let Some(mut metrics) = self.metrics.get_mut(deployment_id) {
            metrics.active_requests = metrics.active_requests.saturating_sub(1);
        }
    }

    pub fn get_metrics(&self) -> HashMap<String, serde_json::Value> {
        self.metrics
            .iter()
            .map(|entry| {
                let metrics = entry.value();
                let value = serde_json::json!({
                    "requests": metrics.requests,
                    "success_rate": (metrics.requests > 0).then_some(metrics.success_rate),
                    "latency_ms": metrics.latency_ms,
                    "cost_per_request": metrics.cost_per_request,
                    "active_requests": metrics.active_requests,
                });
                (entry.key().clone(), value)
            })
            .collect()
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn ids(names: &[&str]) -> Vec<String> {
        names.iter().map(|name| name.to_string()).collect()
    }

    #[test]
    fn strategy_names_round_trip() {
        for name in Strategy::NAMES {
            assert_eq!(Strategy::parse(name).map(Strategy::name), Some(name));
        }
        assert_eq!(Strategy::parse("round_robin"), None);
    }

    #[test]
    fn no_deployments_selects_nothing() {
        assert_eq!(
            AdvancedRouter::new(Strategy::SimpleShuffle).select(&[]),
            None
        );
    }

    #[test]
    fn unmeasured_first_and_only_failed_last() {
        let router = AdvancedRouter::new(Strategy::LatencyBased);
        router.update_metrics("failing", 1.0, false, 0.0);
        router.update_metrics("slow", 900.0, true, 0.0);

        assert_eq!(router.select(&ids(&["failing", "slow", "new"])), Some(2));
        assert_eq!(router.select(&ids(&["failing", "slow"])), Some(1));
        assert_eq!(router.select(&ids(&["failing"])), Some(0));
    }

    #[test]
    fn active_requests_do_not_go_below_zero() {
        let router = AdvancedRouter::new(Strategy::LeastBusy);
        router.increment_active("a");
        router.decrement_active("a");
        router.decrement_active("a");
        router.increment_active("a");

        assert_eq!(router.get_metrics()["a"]["active_requests"], 1);
        assert_eq!(router.select(&ids(&["a", "b"])), Some(1));
    }
}
