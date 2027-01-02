//! High-performance Rust acceleration for LiteLLM
//!
//! This module provides Rust-accelerated implementations of core LiteLLM
//! functionality including routing, token counting, rate limiting, and
//! connection pooling.

use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use pyo3::types::{PyDict, PyList};
use pyo3::IntoPyObjectExt;
use std::collections::HashMap;

/// Generate a random index in [0, len) without modulo bias
///
fn random_index(len: usize) -> usize {
    if len == 0 {
        return 0;
    }
    rand::random_range(0..len)
}

// Helper function to convert HashMap<String, serde_json::Value> to PyDict
fn convert_hashmap_to_pydict(
    py: Python,
    map: HashMap<String, serde_json::Value>,
) -> PyResult<Py<PyAny>> {
    let dict = PyDict::new(py);

    for (key, value) in map {
        let py_value = convert_json_value_to_py(py, value)?;
        dict.set_item(key, py_value)?;
    }

    Ok(dict.into())
}

// Helper function to convert serde_json::Value to Python object
fn convert_json_value_to_py(py: Python, value: serde_json::Value) -> PyResult<Py<PyAny>> {
    match value {
        serde_json::Value::Null => Ok(py.None()),
        serde_json::Value::Bool(b) => b.into_py_any(py),
        serde_json::Value::Number(n) => {
            if let Some(i) = n.as_i64() {
                i.into_py_any(py)
            } else if let Some(f) = n.as_f64() {
                f.into_py_any(py)
            } else {
                Ok(py.None())
            }
        }
        serde_json::Value::String(s) => s.into_py_any(py),
        serde_json::Value::Array(arr) => {
            let py_list = PyList::empty(py);
            for item in arr {
                let py_item = convert_json_value_to_py(py, item)?;
                py_list.append(py_item)?;
            }
            Ok(py_list.into())
        }
        serde_json::Value::Object(obj) => {
            let dict = PyDict::new(py);
            for (key, value) in obj {
                let py_value = convert_json_value_to_py(py, value)?;
                dict.set_item(key, py_value)?;
            }
            Ok(dict.into())
        }
    }
}

pub mod connection_pool;
pub mod core;
pub mod feature_flags;
pub mod performance_monitor;
pub mod pricing;
pub mod rate_limiter;
pub mod tokens;

// ============================================================
// PyO3 Classes for Shimming
// ============================================================

/// Token counter class that can be used to replace LiteLLM's token counting
#[pyclass]
#[derive(Clone)]
pub struct SimpleTokenCounter {
    model_max_tokens: usize,
}

#[pymethods]
impl SimpleTokenCounter {
    #[new]
    #[pyo3(signature = (model_max_tokens=4096))]
    fn new(model_max_tokens: usize) -> Self {
        // Validate model_max_tokens is positive
        Self {
            model_max_tokens: model_max_tokens.max(1),
        }
    }

    /// Count tokens in a text string
    #[pyo3(signature = (text, model=None))]
    fn count_tokens(&self, text: &str, model: Option<&str>) -> PyResult<usize> {
        tokens::count_tokens(text, model).map_err(pyo3::exceptions::PyValueError::new_err)
    }

    /// Count tokens for multiple texts at once
    #[pyo3(signature = (texts, model=None))]
    fn count_tokens_batch(&self, texts: Vec<String>, model: Option<&str>) -> PyResult<Vec<usize>> {
        tokens::count_tokens_batch(&texts, model).map_err(pyo3::exceptions::PyValueError::new_err)
    }

    /// Estimate cost for a request
    fn estimate_cost(
        &self,
        input_tokens: usize,
        output_tokens: usize,
        model: &str,
    ) -> PyResult<f64> {
        tokens::estimate_cost(input_tokens, output_tokens, model)
            .map_err(pyo3::exceptions::PyValueError::new_err)
    }

    /// Get model limits
    fn get_model_limits(&self, py: Python, model: &str) -> PyResult<Py<PyAny>> {
        let limits = tokens::get_model_limits(model);
        convert_hashmap_to_pydict(py, limits)
    }

    /// Validate input doesn't exceed model limits
    fn validate_input(&self, text: &str, model: &str) -> PyResult<bool> {
        tokens::validate_input(text, model).map_err(pyo3::exceptions::PyValueError::new_err)
    }

    #[getter]
    fn model_max_tokens(&self) -> usize {
        self.model_max_tokens
    }
}

/// Rate limiter class with token bucket and sliding window algorithms
#[pyclass]
pub struct SimpleRateLimiter {
    limiter: rate_limiter::RateLimiter,
    default_key: String,
}

#[pymethods]
impl SimpleRateLimiter {
    #[new]
    #[pyo3(signature = (requests_per_minute=60))]
    fn new(requests_per_minute: u64) -> Self {
        // Configure default rate limit with proper calculations
        let requests_per_second = (requests_per_minute as f64 / 60.0).ceil() as u64;
        let burst_size = ((requests_per_minute as f64 / 10.0).ceil() as u64).max(5);

        let config = rate_limiter::RateLimitConfig {
            requests_per_second,
            requests_per_minute,
            requests_per_hour: requests_per_minute * 60,
            burst_size,
        };
        // Each instance owns its limiter, so creating another instance
        // neither changes these limits nor resets this instance's counters.
        let limiter = rate_limiter::RateLimiter::with_default_config(config.clone());
        let default_key = "default".to_string();
        limiter.set_config(&default_key, config);
        Self {
            limiter,
            default_key,
        }
    }

    /// Check if a request is allowed
    #[pyo3(signature = (key=None))]
    fn check(&self, py: Python, key: Option<&str>) -> PyResult<Py<PyAny>> {
        let key = key.unwrap_or(&self.default_key);
        let result = self.limiter.check_rate_limit(key);

        let dict = PyDict::new(py);
        dict.set_item("allowed", result.allowed)?;
        dict.set_item("reason", result.reason)?;
        dict.set_item("remaining_requests", result.remaining_requests)?;
        if let Some(retry_after) = result.retry_after_ms {
            dict.set_item("retry_after_ms", retry_after)?;
        }
        Ok(dict.into())
    }

    /// Check rate limit and return boolean (simpler interface)
    #[pyo3(signature = (key=None))]
    fn is_allowed(&self, key: Option<&str>) -> bool {
        let key = key.unwrap_or(&self.default_key);
        self.limiter.check_rate_limit(key).allowed
    }

    /// Get remaining requests for a key
    #[pyo3(signature = (key=None))]
    fn get_remaining(&self, key: Option<&str>) -> u64 {
        let key = key.unwrap_or(&self.default_key);
        self.limiter.get_remaining_requests(key)
    }

    /// Get statistics for this limiter's keys
    fn get_stats(&self, py: Python) -> PyResult<Py<PyAny>> {
        let stats = self.limiter.get_stats();
        convert_hashmap_to_pydict(py, stats)
    }

    /// Remove a single key and its rate-limit state
    #[pyo3(signature = (key=None))]
    fn remove_key(&self, key: Option<&str>) -> bool {
        let key = key.unwrap_or(&self.default_key);
        self.limiter.remove_key(key)
    }

    /// Remove keys that have been idle longer than max_idle_ms
    #[pyo3(signature = (max_idle_ms=3_600_000))]
    fn cleanup_idle(&self, max_idle_ms: u64) -> usize {
        self.limiter.cleanup_idle(max_idle_ms)
    }
}

/// Connection pool class for managing API connections
#[pyclass]
pub struct SimpleConnectionPool;

#[pymethods]
impl SimpleConnectionPool {
    #[new]
    #[pyo3(signature = (_pool_name="default"))]
    fn new(_pool_name: &str) -> Self {
        Self
    }

    /// Get a connection to an endpoint
    fn get_connection(&self, endpoint: &str) -> Option<String> {
        connection_pool::get_connection(endpoint)
    }

    /// Return a connection to the pool
    fn return_connection(&self, connection_id: &str) {
        connection_pool::return_connection(connection_id);
    }

    /// Check health of a connection
    fn health_check(&self, connection_id: &str) -> bool {
        connection_pool::health_check_connection(connection_id)
    }

    /// Clean up expired connections
    fn cleanup(&self) {
        connection_pool::cleanup_expired_connections();
    }

    /// Get pool statistics
    fn get_stats(&self, py: Python) -> PyResult<Py<PyAny>> {
        let stats = connection_pool::get_connection_pool_stats();
        convert_hashmap_to_pydict(py, stats)
    }
}

/// Router that picks among the deployments of a model by strategy.
///
/// `least_busy`, `latency_based` and `cost_based` choose from the metrics reported through
/// `update_metrics`, `increment_active` and `decrement_active`, keyed by `model_info.id`.
#[pyclass]
pub struct AdvancedRouter {
    router: core::AdvancedRouter,
}

/// The `model_info.id` of a deployment, if it has one.
fn deployment_id(deployment: &Bound<'_, PyDict>) -> Option<String> {
    let model_info = deployment.get_item("model_info").ok()??;
    let id = model_info.cast::<PyDict>().ok()?.get_item("id").ok()??;
    id.extract().ok()
}

#[pymethods]
impl AdvancedRouter {
    #[new]
    #[pyo3(signature = (strategy="simple_shuffle"))]
    fn new(strategy: &str) -> PyResult<Self> {
        let strategy = core::Strategy::parse(strategy).ok_or_else(|| {
            PyValueError::new_err(format!(
                "unknown routing strategy {strategy:?}, expected one of: {}",
                core::Strategy::NAMES.join(", ")
            ))
        })?;
        Ok(Self {
            router: core::AdvancedRouter::new(strategy),
        })
    }

    /// Get an available deployment for a model
    #[pyo3(signature = (model_list, model, blocked_models=None))]
    fn get_available_deployment(
        &self,
        py: Python,
        model_list: Vec<Py<PyAny>>,
        model: String,
        blocked_models: Option<Vec<String>>,
    ) -> PyResult<Option<Py<PyAny>>> {
        let blocked = blocked_models.unwrap_or_default();
        let mut available: Vec<Py<PyAny>> = Vec::new();
        let mut ids: Vec<String> = Vec::new();

        for item in model_list.iter() {
            if let Ok(dict) = item.cast_bound::<PyDict>(py) {
                if let Ok(Some(name)) = dict.get_item("model_name") {
                    if let Ok(name_str) = name.extract::<String>() {
                        if name_str == model && !blocked.contains(&name_str) {
                            let id = deployment_id(dict);
                            let strategy = self.router.strategy();
                            if id.is_none() && strategy != core::Strategy::SimpleShuffle {
                                return Err(PyValueError::new_err(format!(
                                    "strategy {:?} needs a string model_info.id on every \
                                     deployment of {model:?}",
                                    strategy.name()
                                )));
                            }
                            ids.push(id.unwrap_or_default());
                            available.push(item.clone_ref(py));
                        }
                    }
                }
            }
        }

        // No matching model found - return None instead of silently using wrong model
        Ok(self
            .router
            .select(&ids)
            .map(|index| available[index].clone_ref(py)))
    }

    /// Record a finished request for a deployment
    #[pyo3(signature = (deployment_id, latency_ms, success=true, cost=0.0))]
    fn update_metrics(
        &self,
        deployment_id: &str,
        latency_ms: f64,
        success: bool,
        cost: f64,
    ) -> PyResult<()> {
        if !latency_ms.is_finite() || !cost.is_finite() {
            return Err(PyValueError::new_err(
                "latency_ms and cost must be finite numbers",
            ));
        }
        self.router
            .update_metrics(deployment_id, latency_ms, success, cost);
        Ok(())
    }

    /// Count a request that starts on a deployment
    fn increment_active(&self, deployment_id: &str) {
        self.router.increment_active(deployment_id);
    }

    /// Count a request that ended on a deployment
    fn decrement_active(&self, deployment_id: &str) {
        self.router.decrement_active(deployment_id);
    }

    /// Get the metrics of every deployment seen so far
    fn get_metrics(&self, py: Python) -> PyResult<Py<PyAny>> {
        convert_hashmap_to_pydict(py, self.router.get_metrics())
    }

    #[getter]
    fn strategy(&self) -> &str {
        self.router.strategy().name()
    }
}

// ============================================================
// Standalone Functions
// ============================================================

/// Check if Rust acceleration is available
#[pyfunction]
fn rust_acceleration_available() -> bool {
    true
}

/// Apply acceleration patches to LiteLLM
#[pyfunction]
fn apply_acceleration() -> bool {
    // In a real implementation, this would apply monkeypatches
    true
}

/// Remove acceleration patches
#[pyfunction]
fn remove_acceleration() {
    // In a real implementation, this would remove monkeypatches
}

/// Basic health check
#[pyfunction]
fn health_check(py: Python) -> PyResult<Py<PyAny>> {
    let dict = PyDict::new(py);
    dict.set_item("status", "ok")?;
    dict.set_item("rust_available", true)?;

    let components = PyList::new(py, ["core", "tokens", "connection_pool", "rate_limiter"])?;
    dict.set_item("components", components)?;

    Ok(dict.into())
}

/// Check if a feature is enabled
#[pyfunction]
#[pyo3(signature = (feature_name, request_id=None))]
fn is_enabled(feature_name: String, request_id: Option<String>) -> bool {
    feature_flags::is_feature_enabled(&feature_name, request_id.as_deref())
}

/// Get feature status
#[pyfunction]
fn get_feature_status(py: Python) -> PyResult<Py<PyAny>> {
    let status = feature_flags::get_all_feature_status();
    convert_hashmap_to_pydict(py, status)
}

/// Reset errors for features
#[pyfunction]
#[pyo3(signature = (feature_name=None))]
fn reset_errors(feature_name: Option<String>) {
    feature_flags::reset_feature_errors(feature_name.as_deref());
}

/// Record performance metrics
#[pyfunction]
#[pyo3(signature = (component, operation, duration_ms, success=None, input_size=None, output_size=None))]
fn record_performance(
    component: String,
    operation: String,
    duration_ms: f64,
    success: Option<bool>,
    input_size: Option<usize>,
    output_size: Option<usize>,
) {
    performance_monitor::record_performance(
        &component,
        &operation,
        duration_ms,
        success.unwrap_or(true),
        input_size,
        output_size,
        None, // Simplify for now - metadata can be added later
    );
}

/// Get performance statistics
#[pyfunction]
#[pyo3(signature = (component=None))]
fn get_performance_stats(py: Python, component: Option<String>) -> PyResult<Py<PyAny>> {
    let stats = performance_monitor::get_performance_stats(component.as_deref());
    convert_hashmap_to_pydict(py, stats)
}

/// Get pricing status and metrics
#[pyfunction]
fn get_pricing_status(py: Python) -> PyResult<Py<PyAny>> {
    let status = pricing::get_pricing_status();
    convert_json_value_to_py(py, status)
}

/// Compare implementations
#[pyfunction]
fn compare_implementations(
    py: Python,
    rust_component: String,
    python_component: String,
) -> PyResult<Py<PyAny>> {
    let comparison =
        performance_monitor::compare_implementations(&rust_component, &python_component);
    convert_hashmap_to_pydict(py, comparison)
}

/// Get optimization recommendations
#[pyfunction]
fn get_recommendations(py: Python) -> PyResult<Py<PyAny>> {
    let recommendations = performance_monitor::get_recommendations();
    let py_list = PyList::empty(py);

    for rec in recommendations {
        let rec_dict = PyDict::new(py);
        for (key, value) in rec {
            let py_value = convert_json_value_to_py(py, value)?;
            rec_dict.set_item(key, py_value)?;
        }
        py_list.append(rec_dict)?;
    }

    Ok(py_list.into())
}

/// Export performance data
#[pyfunction]
#[pyo3(signature = (component=None, format=None))]
fn export_performance_data(component: Option<String>, format: Option<String>) -> String {
    performance_monitor::export_performance_data(
        component.as_deref(),
        format.as_deref().unwrap_or("json"),
    )
}

/// Get patch status
#[pyfunction]
fn get_patch_status(py: Python) -> PyResult<Py<PyAny>> {
    let dict = PyDict::new(py);
    dict.set_item("applied", true)?;

    let components = PyList::new(
        py,
        [
            "routing",
            "token_counting",
            "rate_limiting",
            "connection_pooling",
        ],
    )?;
    dict.set_item("components", components)?;

    Ok(dict.into())
}

// ============================================================
// Rate Limiter Functions (exposed to Python)
// ============================================================

/// Check if a request is allowed under rate limits
#[pyfunction]
fn check_rate_limit(py: Python, key: String) -> PyResult<Py<PyAny>> {
    let result = rate_limiter::check_rate_limit(&key);
    let dict = PyDict::new(py);
    dict.set_item("allowed", result.allowed)?;
    dict.set_item("reason", result.reason)?;
    dict.set_item("remaining_requests", result.remaining_requests)?;
    if let Some(retry_after) = result.retry_after_ms {
        dict.set_item("retry_after_ms", retry_after)?;
    }
    Ok(dict.into())
}

/// Get rate limit statistics
#[pyfunction]
fn get_rate_limit_stats(py: Python) -> PyResult<Py<PyAny>> {
    let stats = rate_limiter::get_rate_limit_stats();
    convert_hashmap_to_pydict(py, stats)
}

/// Remove a single key from the global rate limiter
#[pyfunction]
fn remove_rate_limit_key(key: String) -> bool {
    rate_limiter::remove_rate_limit_key(&key)
}

/// Remove idle keys from the global rate limiter
#[pyfunction]
#[pyo3(signature = (max_idle_ms=3_600_000))]
fn cleanup_idle_rate_limits(max_idle_ms: u64) -> usize {
    rate_limiter::cleanup_idle_rate_limits(max_idle_ms)
}

// ============================================================
// Connection Pool Functions (exposed to Python)
// ============================================================

/// Get a connection from the pool for an endpoint
#[pyfunction]
fn get_connection(endpoint: String) -> Option<String> {
    connection_pool::get_connection(&endpoint)
}

/// Return a connection to the pool
#[pyfunction]
fn return_connection(connection_id: String) {
    connection_pool::return_connection(&connection_id);
}

/// Remove a connection from the pool
#[pyfunction]
fn remove_connection(connection_id: String) {
    connection_pool::remove_connection(&connection_id);
}

/// Health check a connection
#[pyfunction]
fn health_check_connection(connection_id: String) -> bool {
    connection_pool::health_check_connection(&connection_id)
}

/// Clean up expired connections
#[pyfunction]
fn cleanup_expired_connections() {
    connection_pool::cleanup_expired_connections();
}

/// Get connection pool statistics
#[pyfunction]
fn get_connection_pool_stats(py: Python) -> PyResult<Py<PyAny>> {
    let stats = connection_pool::get_connection_pool_stats();
    convert_hashmap_to_pydict(py, stats)
}

// ============================================================
// Routing Functions (exposed to Python)
// ============================================================

/// Get an available deployment for a model
/// This is a simplified version that demonstrates the routing capability
#[pyfunction]
#[pyo3(signature = (model_list, model, blocked_models=None, _context=None, _settings=None))]
fn get_available_deployment(
    py: Python,
    model_list: Vec<Py<PyAny>>,
    model: String,
    blocked_models: Option<Vec<String>>,
    _context: Option<Py<PyAny>>,
    _settings: Option<Py<PyAny>>,
) -> PyResult<Option<Py<PyAny>>> {
    // Filter model_list to find matching models
    let mut available: Vec<Py<PyAny>> = Vec::new();
    let blocked = blocked_models.unwrap_or_default();

    for item in model_list.iter() {
        // Extract model_name from dict with validation
        if let Ok(dict) = item.cast_bound::<PyDict>(py) {
            if let Ok(Some(name)) = dict.get_item("model_name") {
                if let Ok(name_str) = name.extract::<String>() {
                    if name_str == model && !blocked.contains(&name_str) {
                        available.push(item.clone_ref(py));
                    }
                }
            }
        }
    }

    // Return a matching model if found
    if !available.is_empty() {
        let index = random_index(available.len());
        return Ok(Some(available[index].clone_ref(py)));
    }

    // No matching model found - return None instead of silently using wrong model
    // This forces the caller to handle the case explicitly
    Ok(None)
}

/// Python module definition
#[pymodule]
fn _rust(m: &Bound<'_, PyModule>) -> PyResult<()> {
    // Add version constant
    m.add("__version__", env!("FAST_LITELLM_VERSION"))?;
    m.add("RUST_ACCELERATION_AVAILABLE", true)?;

    // Core functions
    m.add_function(wrap_pyfunction!(rust_acceleration_available, m)?)?;
    m.add_function(wrap_pyfunction!(apply_acceleration, m)?)?;
    m.add_function(wrap_pyfunction!(remove_acceleration, m)?)?;
    m.add_function(wrap_pyfunction!(health_check, m)?)?;

    // Feature flag functions
    m.add_function(wrap_pyfunction!(is_enabled, m)?)?;
    m.add_function(wrap_pyfunction!(get_feature_status, m)?)?;
    m.add_function(wrap_pyfunction!(reset_errors, m)?)?;

    // Performance monitoring functions
    m.add_function(wrap_pyfunction!(record_performance, m)?)?;
    m.add_function(wrap_pyfunction!(get_performance_stats, m)?)?;
    m.add_function(wrap_pyfunction!(get_pricing_status, m)?)?;
    m.add_function(wrap_pyfunction!(compare_implementations, m)?)?;
    m.add_function(wrap_pyfunction!(get_recommendations, m)?)?;
    m.add_function(wrap_pyfunction!(export_performance_data, m)?)?;
    m.add_function(wrap_pyfunction!(get_patch_status, m)?)?;

    // Rate limiter functions
    m.add_function(wrap_pyfunction!(check_rate_limit, m)?)?;
    m.add_function(wrap_pyfunction!(get_rate_limit_stats, m)?)?;
    m.add_function(wrap_pyfunction!(remove_rate_limit_key, m)?)?;
    m.add_function(wrap_pyfunction!(cleanup_idle_rate_limits, m)?)?;

    // Connection pool functions
    m.add_function(wrap_pyfunction!(get_connection, m)?)?;
    m.add_function(wrap_pyfunction!(return_connection, m)?)?;
    m.add_function(wrap_pyfunction!(remove_connection, m)?)?;
    m.add_function(wrap_pyfunction!(health_check_connection, m)?)?;
    m.add_function(wrap_pyfunction!(cleanup_expired_connections, m)?)?;
    m.add_function(wrap_pyfunction!(get_connection_pool_stats, m)?)?;

    // Routing functions
    m.add_function(wrap_pyfunction!(get_available_deployment, m)?)?;

    // Add classes for shimming
    m.add_class::<SimpleTokenCounter>()?;
    m.add_class::<SimpleRateLimiter>()?;
    m.add_class::<SimpleConnectionPool>()?;
    m.add_class::<AdvancedRouter>()?;

    Ok(())
}
