use dashmap::DashMap;
use serde::{Deserialize, Serialize};
/// Core routing and load balancing functionality
use std::collections::HashMap;

/// Supported routing strategies for [`AdvancedRouter`].
pub const VALID_STRATEGIES: &[&str] = &[
    "simple_shuffle",
    "least_busy",
    "latency_based",
    "cost_based",
];

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct RouteConfig {
    pub strategy: String,
    pub endpoints: Vec<String>,
    pub weights: Option<Vec<f64>>,
}

pub struct AdvancedRouter {
    routes: DashMap<String, RouteConfig>,
    metrics: DashMap<String, RouteMetrics>,
}

#[derive(Debug, Clone)]
struct RouteMetrics {
    latency_ms: f64,
    success_rate: f64,
    cost_per_request: f64,
    active_requests: u32,
    samples: u64,
}

impl Default for AdvancedRouter {
    fn default() -> Self {
        Self::new()
    }
}

impl AdvancedRouter {
    pub fn new() -> Self {
        Self {
            routes: DashMap::new(),
            metrics: DashMap::new(),
        }
    }

    pub fn add_route(&self, name: String, config: RouteConfig) {
        self.routes.insert(name, config);
    }

    pub fn select_endpoint(&self, route_name: &str) -> Option<String> {
        let route = self.routes.get(route_name)?;
        let index = self.select_index(&route.strategy, &route.endpoints)?;
        route.endpoints.get(index).cloned()
    }

    /// Select the index of the best endpoint from `endpoints` using `strategy`.
    pub fn select_index(&self, strategy: &str, endpoints: &[String]) -> Option<usize> {
        if endpoints.is_empty() {
            return None;
        }

        match strategy {
            "simple_shuffle" => self.simple_shuffle_index(endpoints.len()),
            "least_busy" => self.least_busy_index(endpoints),
            "latency_based" => self.latency_based_index(endpoints),
            "cost_based" => self.cost_based_index(endpoints),
            _ => self.simple_shuffle_index(endpoints.len()),
        }
    }

    fn simple_shuffle_index(&self, len: usize) -> Option<usize> {
        if len == 0 {
            return None;
        }
        Some(rand::random_range(0..len))
    }

    fn least_busy_index(&self, endpoints: &[String]) -> Option<usize> {
        let mut best_index = None;
        let mut min_requests = u32::MAX;

        for (i, endpoint) in endpoints.iter().enumerate() {
            if let Some(metrics) = self.metrics.get(endpoint) {
                if metrics.active_requests < min_requests {
                    min_requests = metrics.active_requests;
                    best_index = Some(i);
                }
            } else {
                // No metrics means unused endpoint (0 active requests), prefer it
                return Some(i);
            }
        }

        best_index.or(Some(0))
    }

    fn latency_based_index(&self, endpoints: &[String]) -> Option<usize> {
        let mut best_index = None;
        let mut min_latency = f64::MAX;

        for (i, endpoint) in endpoints.iter().enumerate() {
            if let Some(metrics) = self.metrics.get(endpoint) {
                if metrics.samples > 0 && metrics.latency_ms < min_latency {
                    min_latency = metrics.latency_ms;
                    best_index = Some(i);
                }
            }
        }

        best_index.or(Some(0))
    }

    fn cost_based_index(&self, endpoints: &[String]) -> Option<usize> {
        let mut best_index = None;
        let mut min_cost = f64::MAX;

        for (i, endpoint) in endpoints.iter().enumerate() {
            if let Some(metrics) = self.metrics.get(endpoint) {
                if metrics.samples > 0 && metrics.cost_per_request < min_cost {
                    min_cost = metrics.cost_per_request;
                    best_index = Some(i);
                }
            }
        }

        best_index.or(Some(0))
    }

    pub fn update_metrics(&self, endpoint: &str, latency: f64, success: bool, cost: f64) {
        let success_val = if success { 1.0 } else { 0.0 };
        let mut metrics =
            self.metrics
                .entry(endpoint.to_string())
                .or_insert_with(|| RouteMetrics {
                    latency_ms: latency,
                    success_rate: success_val,
                    cost_per_request: cost,
                    active_requests: 0,
                    samples: 0,
                });

        if metrics.samples == 0 {
            metrics.latency_ms = latency;
            metrics.success_rate = success_val;
            metrics.cost_per_request = cost;
        } else {
            // Exponential moving average: new_value * alpha + old_value * (1 - alpha)
            // Using alpha = 0.1 means new observations have 10% weight
            metrics.latency_ms = 0.1 * latency + 0.9 * metrics.latency_ms;
            metrics.success_rate = 0.1 * success_val + 0.9 * metrics.success_rate;
            metrics.cost_per_request = 0.1 * cost + 0.9 * metrics.cost_per_request;
        }
        metrics.samples += 1;
    }

    pub fn increment_active_requests(&self, endpoint: &str) {
        let mut metrics =
            self.metrics
                .entry(endpoint.to_string())
                .or_insert_with(|| RouteMetrics {
                    latency_ms: 0.0,
                    success_rate: 1.0,
                    cost_per_request: 0.0,
                    active_requests: 0,
                    samples: 0,
                });
        metrics.active_requests += 1;
    }

    pub fn decrement_active_requests(&self, endpoint: &str) {
        if let Some(mut metrics) = self.metrics.get_mut(endpoint) {
            if metrics.active_requests > 0 {
                metrics.active_requests -= 1;
            }
        }
    }

    pub fn get_metrics(&self) -> HashMap<String, serde_json::Value> {
        let mut result = HashMap::new();

        for entry in self.metrics.iter() {
            let endpoint = entry.key();
            let metrics = entry.value();

            let mut endpoint_metrics = HashMap::new();
            endpoint_metrics.insert(
                "latency_ms".to_string(),
                serde_json::Number::from_f64(metrics.latency_ms)
                    .map(serde_json::Value::Number)
                    .unwrap_or_else(|| serde_json::Value::Number(serde_json::Number::from(0))),
            );
            endpoint_metrics.insert(
                "success_rate".to_string(),
                serde_json::Number::from_f64(metrics.success_rate)
                    .map(serde_json::Value::Number)
                    .unwrap_or_else(|| serde_json::Value::Number(serde_json::Number::from(0))),
            );
            endpoint_metrics.insert(
                "cost_per_request".to_string(),
                serde_json::Number::from_f64(metrics.cost_per_request)
                    .map(serde_json::Value::Number)
                    .unwrap_or_else(|| serde_json::Value::Number(serde_json::Number::from(0))),
            );
            endpoint_metrics.insert(
                "active_requests".to_string(),
                serde_json::Value::Number(serde_json::Number::from(metrics.active_requests)),
            );

            result.insert(
                endpoint.clone(),
                serde_json::Value::Object(endpoint_metrics.into_iter().collect()),
            );
        }

        result
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_least_busy_tracks_active_without_prior_metrics() {
        let router = AdvancedRouter::new();
        let endpoints = vec!["dep-a".to_string(), "dep-b".to_string()];

        router.increment_active_requests("dep-a");
        assert_eq!(router.select_index("least_busy", &endpoints), Some(1));

        router.increment_active_requests("dep-b");
        router.increment_active_requests("dep-b");
        assert_eq!(router.select_index("least_busy", &endpoints), Some(0));

        router.decrement_active_requests("dep-b");
        router.decrement_active_requests("dep-b");
        assert_eq!(router.select_index("least_busy", &endpoints), Some(1));
    }

    #[test]
    fn test_latency_and_cost_ignore_active_only_entries() {
        let router = AdvancedRouter::new();
        let endpoints = vec!["dep-a".to_string(), "dep-b".to_string()];

        router.increment_active_requests("dep-a");
        router.update_metrics("dep-b", 50.0, true, 0.02);

        assert_eq!(router.select_index("latency_based", &endpoints), Some(1));
        assert_eq!(router.select_index("cost_based", &endpoints), Some(1));

        router.update_metrics("dep-a", 10.0, true, 0.005);
        assert_eq!(router.select_index("latency_based", &endpoints), Some(0));
        assert_eq!(router.select_index("cost_based", &endpoints), Some(0));
    }
}
