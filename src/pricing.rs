//! Model pricing and context window data loaded from LiteLLM's pricing JSON.
//! This provides up-to-date pricing for hundreds of models.
//!
//! To update pricing, run:
//! ```bash
//! DOWNLOAD_MODEL_PRICING=1 cargo build
//! ```

use dashmap::DashMap;
use serde::Deserialize;
use std::collections::HashMap;
use std::fs;
use std::sync::atomic::{AtomicUsize, Ordering};
use std::sync::OnceLock;

/// Tracks pricing data loading status and metrics
struct PricingStats {
    /// Number of models loaded from JSON
    models_loaded: AtomicUsize,
    /// Number of lookup failures (model not found)
    lookup_failures: AtomicUsize,
    /// Whether the JSON file was successfully loaded
    json_loaded_successfully: AtomicUsize, // 0 = no, 1 = yes
}

impl PricingStats {
    const fn new() -> Self {
        Self {
            models_loaded: AtomicUsize::new(0),
            lookup_failures: AtomicUsize::new(0),
            json_loaded_successfully: AtomicUsize::new(0),
        }
    }

    fn record_model_load(&self, count: usize) {
        self.models_loaded.store(count, Ordering::Relaxed);
    }

    fn record_lookup_failure(&self) {
        self.lookup_failures.fetch_add(1, Ordering::Relaxed);
    }

    fn record_json_loaded(&self, success: bool) {
        self.json_loaded_successfully
            .store(if success { 1 } else { 0 }, Ordering::Relaxed);
    }

    fn json_loaded(&self) -> bool {
        self.json_loaded_successfully.load(Ordering::Relaxed) == 1
    }
}

/// Pricing data structure from LiteLLM's model_prices_and_context_window.json
#[derive(Debug, Clone, Deserialize)]
pub struct ModelPricing {
    pub litellm_provider: Option<String>,
    pub mode: Option<String>,
    #[serde(default)]
    pub max_input_tokens: Option<u32>,
    #[serde(default)]
    pub max_output_tokens: Option<u32>,
    #[serde(default)]
    pub max_tokens: Option<u32>,
    #[serde(default)]
    pub input_cost_per_token: Option<f64>,
    #[serde(default)]
    pub output_cost_per_token: Option<f64>,
    #[serde(default)]
    pub output_cost_per_image: Option<f64>,
    #[serde(default)]
    pub input_cost_per_pixel: Option<f64>,
}

/// Loaded pricing data
pub struct PricingData {
    /// Map of model name -> pricing info
    pub models: HashMap<String, ModelPricing>,
    /// Cache for fast lookups: input model -> matching key in `models`, if any
    lookup_cache: DashMap<String, Option<String>>,
}

impl PricingData {
    /// Create new pricing data with empty maps
    pub fn new() -> Self {
        Self {
            models: HashMap::new(),
            lookup_cache: DashMap::new(),
        }
    }

    /// Insert a model with its pricing
    pub fn insert(&mut self, model: String, pricing: ModelPricing) {
        self.models.insert(model, pricing);
        self.lookup_cache.clear();
    }

    /// Find pricing for a model, trying various name normalizations
    pub fn find_pricing(&self, model: &str) -> Option<&ModelPricing> {
        let cached = self.lookup_cache.get(model).map(|key| key.clone());
        let matched_key = cached.unwrap_or_else(|| {
            let key = self.find_matching_key(model);
            self.lookup_cache.insert(model.to_string(), key.clone());
            key
        });

        let result = matched_key.and_then(|key| self.models.get(&key));

        // Record failure if not found
        if result.is_none() {
            get_pricing_stats().record_lookup_failure();
        }

        result
    }

    /// Key in `models` that `model` refers to, after name normalization
    fn find_matching_key(&self, model: &str) -> Option<String> {
        // Direct match
        if self.models.contains_key(model) {
            return Some(model.to_string());
        }

        // Try without provider prefix (e.g., "gpt-4" from "azure/gpt-4")
        if let Some(slash_pos) = model.find('/') {
            let without_prefix = &model[slash_pos + 1..];
            if let Some(pricing) = self.models.get(without_prefix) {
                // Make sure it's not chat+completion mode confusion
                if pricing
                    .mode
                    .as_ref()
                    .map(|m| m.contains("chat"))
                    .unwrap_or(true)
                {
                    return Some(without_prefix.to_string());
                }
            }
        }

        // Try with common provider prefixes
        ["openai/", "azure/", "anthropic.", "google/", "bedrock/"]
            .iter()
            .map(|prefix| format!("{prefix}{model}"))
            .find(|key| self.models.contains_key(key))
    }

    /// Get input cost per 1M tokens for a model
    pub fn get_input_cost_per_1m(&self, model: &str) -> Option<f64> {
        self.find_pricing(model)
            .and_then(|p| p.input_cost_per_token)
            .map(|cost| cost * 1_000_000.0)
    }

    /// Get output cost per 1M tokens for a model
    pub fn get_output_cost_per_1m(&self, model: &str) -> Option<f64> {
        self.find_pricing(model)
            .and_then(|p| p.output_cost_per_token)
            .map(|cost| cost * 1_000_000.0)
    }

    /// Get context window (max input + max output) for a model
    pub fn get_context_window(&self, model: &str) -> Option<u32> {
        self.find_pricing(model).and_then(|p| {
            let input = p.max_input_tokens.unwrap_or(0);
            let output = p.max_output_tokens.or(p.max_tokens).unwrap_or(0);
            if input > 0 || output > 0 {
                Some(input + output)
            } else {
                None
            }
        })
    }

    /// Get max output tokens for a model
    pub fn get_max_output(&self, model: &str) -> Option<u32> {
        self.find_pricing(model)
            .and_then(|p| p.max_output_tokens.or(p.max_tokens))
    }
}

impl Default for PricingData {
    fn default() -> Self {
        Self::new()
    }
}

/// Pricing JSON embedded at build time.
///
/// `OUT_DIR` is unset in an installed wheel, so reading the file from a path only
/// ever worked for `cargo run` in the source tree: a `pip install` loaded nothing and
/// every model fell back to the hard-coded defaults. build.rs always writes the file,
/// an empty `{}` when the download fails, so this is never absent.
const EMBEDDED_PRICING: &str = include_str!(concat!(env!("OUT_DIR"), "/model_prices.json"));

/// Operator override, deliberately opt-in: a stray `model_prices.json` in whatever
/// directory the process started in used to replace the whole table without a word.
const PRICING_FILE_ENV: &str = "FAST_LITELLM_PRICING_FILE";

/// The pricing JSON to load: the override file when it is named and readable, else
/// the table embedded at build time.
fn read_pricing_json() -> String {
    if let Ok(path) = std::env::var(PRICING_FILE_ENV) {
        match fs::read_to_string(&path) {
            Ok(content) => return content,
            Err(e) => eprintln!(
                "WARNING: {PRICING_FILE_ENV}={path} could not be read ({e}), using the table from build time"
            ),
        }
    }
    EMBEDDED_PRICING.to_string()
}

/// Load pricing data from JSON file
fn load_pricing_data() -> PricingData {
    let mut data = PricingData::new();

    // Get stats reference for recording
    let stats = get_pricing_stats();

    let content = read_pricing_json();
    match serde_json::from_str::<serde_json::Value>(&content) {
        Ok(json) => {
            // Parse the JSON structure (skip "sample_spec" key)
            if let Some(models) = json.as_object() {
                for (model_name, model_data) in models {
                    // Skip the sample_spec entry
                    if model_name == "sample_spec" {
                        continue;
                    }

                    if let Some(pricing_info) = model_data.as_object() {
                        let pricing = ModelPricing {
                            litellm_provider: pricing_info
                                .get("litellm_provider")
                                .and_then(|v| v.as_str().map(String::from)),
                            mode: pricing_info
                                .get("mode")
                                .and_then(|v| v.as_str().map(String::from)),
                            max_input_tokens: pricing_info
                                .get("max_input_tokens")
                                .and_then(|v| v.as_u64().map(|u| u as u32)),
                            max_output_tokens: pricing_info
                                .get("max_output_tokens")
                                .and_then(|v| v.as_u64().map(|u| u as u32)),
                            max_tokens: pricing_info
                                .get("max_tokens")
                                .and_then(|v| v.as_u64().map(|u| u as u32)),
                            input_cost_per_token: pricing_info
                                .get("input_cost_per_token")
                                .and_then(|v| v.as_f64()),
                            output_cost_per_token: pricing_info
                                .get("output_cost_per_token")
                                .and_then(|v| v.as_f64()),
                            output_cost_per_image: pricing_info
                                .get("output_cost_per_image")
                                .and_then(|v| v.as_f64()),
                            input_cost_per_pixel: pricing_info
                                .get("input_cost_per_pixel")
                                .and_then(|v| v.as_f64()),
                        };

                        // Only insert if it has chat/completion mode or has cost info
                        if pricing.mode.is_none()
                            || pricing.mode.as_ref().unwrap() != "image_generation"
                        {
                            data.insert(model_name.clone(), pricing);
                        }
                    }
                }
                eprintln!(
                    "Loaded {} model pricing entries from JSON",
                    data.models.len()
                );
                stats.record_model_load(data.models.len());
                stats.record_json_loaded(true);
            }
        }
        Err(e) => {
            // Only warn once per process
            static WARNED: std::sync::Once = std::sync::Once::new();
            WARNED.call_once(|| {
                eprintln!(
                    "WARNING: Failed to parse model pricing JSON: {}. Using defaults.",
                    e
                );
            });
            stats.record_json_loaded(false);
        }
    }

    data
}

/// Get the global pricing data (loaded once)
pub fn get_pricing_data() -> &'static PricingData {
    static PRICING_DATA: OnceLock<PricingData> = OnceLock::new();
    PRICING_DATA.get_or_init(load_pricing_data)
}

/// Get the global pricing stats
fn get_pricing_stats() -> &'static PricingStats {
    static PRICING_STATS: OnceLock<PricingStats> = OnceLock::new();
    PRICING_STATS.get_or_init(PricingStats::new)
}

/// Get pricing status information
pub fn get_pricing_status() -> serde_json::Value {
    let stats = get_pricing_stats();
    serde_json::json!({
        "json_loaded": stats.json_loaded(),
        "models_loaded": stats.models_loaded.load(Ordering::Relaxed),
        "lookup_failures": stats.lookup_failures.load(Ordering::Relaxed),
    })
}

/// Default pricing for unknown models (fallback)
pub fn default_pricing_for_model(model: &str) -> (f64, f64) {
    let model_lower = model.to_lowercase();

    // GPT-4 class pricing default
    if model_lower.contains("gpt-4") {
        (30.0, 60.0) // $30/$60 per 1M
    }
    // GPT-3.5 class pricing default
    else if model_lower.contains("gpt-3.5") || model_lower.contains("gpt-3") {
        (0.5, 1.5) // $0.50/$1.50 per 1M
    }
    // Claude class default
    else if model_lower.contains("claude") {
        (15.0, 75.0) // $15/$75 per 1M
    }
    // Embeddings
    else if model_lower.contains("embedding") || model_lower.contains("text-embedding") {
        (0.1, 0.0) // $0.10 per 1M input
    }
    // Default
    else {
        (1.0, 2.0) // $1/$2 per 1M
    }
}

/// Default context window for unknown models
pub fn default_context_window_for_model(model: &str) -> u32 {
    let model_lower = model.to_lowercase();

    if model_lower.contains("gpt-4") {
        131072 // 128k
    } else if model_lower.contains("gpt-3.5") {
        16384 // 16k
    } else if model_lower.contains("claude") {
        200000 // 200k
    } else {
        4096 // 4k default
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn pricing(input_cost_per_token: f64) -> ModelPricing {
        ModelPricing {
            litellm_provider: None,
            mode: Some("chat".to_string()),
            max_input_tokens: None,
            max_output_tokens: None,
            max_tokens: None,
            input_cost_per_token: Some(input_cost_per_token),
            output_cost_per_token: None,
            output_cost_per_image: None,
            input_cost_per_pixel: None,
        }
    }

    fn input_cost(data: &PricingData, model: &str) -> Option<f64> {
        data.find_pricing(model)
            .and_then(|p| p.input_cost_per_token)
    }

    #[test]
    fn direct_match_is_found_again_from_cache() {
        let mut data = PricingData::new();
        data.insert("gpt-4o".to_string(), pricing(1.0));
        assert_eq!(input_cost(&data, "gpt-4o"), Some(1.0));
        assert_eq!(input_cost(&data, "gpt-4o"), Some(1.0));
    }

    #[test]
    fn stripped_prefix_match_is_found_again_from_cache() {
        let mut data = PricingData::new();
        data.insert("gpt-4o".to_string(), pricing(1.0));
        assert_eq!(input_cost(&data, "my-gateway/gpt-4o"), Some(1.0));
        assert_eq!(input_cost(&data, "my-gateway/gpt-4o"), Some(1.0));
    }

    #[test]
    fn added_prefix_match_is_found_again_from_cache() {
        for prefix in ["openai/", "azure/", "anthropic.", "google/", "bedrock/"] {
            let mut data = PricingData::new();
            data.insert(format!("{prefix}some-model"), pricing(2.0));
            assert_eq!(input_cost(&data, "some-model"), Some(2.0), "{prefix}");
            assert_eq!(input_cost(&data, "some-model"), Some(2.0), "{prefix}");
        }
    }

    #[test]
    fn unknown_model_stays_unknown_until_inserted() {
        let mut data = PricingData::new();
        data.insert("gpt-4o".to_string(), pricing(1.0));
        assert_eq!(input_cost(&data, "unknown"), None);
        assert_eq!(input_cost(&data, "unknown"), None);

        data.insert("unknown".to_string(), pricing(3.0));
        assert_eq!(input_cost(&data, "unknown"), Some(3.0));
    }
    #[test]
    fn embedded_pricing_json_is_readable_and_well_formed() {
        // The whole wheel path depends on this: an installed package has no OUT_DIR,
        // so anything but the embedded table would load nothing.
        let content = read_pricing_json();
        assert!(!content.trim().is_empty());
        assert!(serde_json::from_str::<serde_json::Value>(&content).is_ok());
    }

    #[test]
    fn a_named_pricing_file_replaces_the_embedded_table() {
        let dir = std::env::temp_dir().join(format!("fast-litellm-pricing-{}", std::process::id()));
        std::fs::create_dir_all(&dir).expect("temp dir");
        let path = dir.join("custom.json");
        std::fs::write(&path, "{\"custom-model\": {\"input_cost_per_token\": 1.0}}")
            .expect("write");

        // SAFETY: single test binary, and both variables are only read here.
        unsafe {
            std::env::set_var(PRICING_FILE_ENV, path.to_str().expect("utf-8 path"));
        }
        let content = read_pricing_json();
        unsafe {
            std::env::remove_var(PRICING_FILE_ENV);
        }
        assert!(content.contains("custom-model"));
        assert!(!content.contains("sample_spec"));

        std::fs::remove_dir_all(&dir).ok();
    }
}
