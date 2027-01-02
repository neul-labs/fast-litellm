"""
Test LiteLLM integration and optional Rust code paths.
"""

import csv
import io
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# CRITICAL: Import fast_litellm FIRST to enable Rust acceleration
import fast_litellm

# Try to import litellm - skip all tests if not available or incompatible
try:
    import litellm  # noqa: F401
except (ImportError, TypeError) as e:
    # TypeError occurs when litellm uses Python 3.10+ syntax on older Python
    pytest.skip(f"litellm not available: {e}", allow_module_level=True)


class TestRustTokenCounting:
    """Check token counting with the default policy"""

    def test_token_counter_import(self):
        """Verify token counter can be imported"""
        from litellm import token_counter

        assert token_counter is not None

    def test_encode_tokens(self):
        """Test token encoding and decoding"""
        from litellm import decode, encode

        # Simple token counting test
        text = "Hello, world! This is a test."
        tokens = encode(model="gpt-3.5-turbo", text=text)

        assert isinstance(tokens, list), "Tokens should be a list"
        assert len(tokens) > 0, "Should have encoded some tokens"

        # Test decoding
        decoded = decode(model="gpt-3.5-turbo", tokens=tokens)
        assert decoded == text, "Decoded text should match original"
        print("✓ Decoded tokens correctly")

    def test_token_counter_with_messages(self):
        """Test token counting for messages"""
        from litellm import token_counter

        messages = [
            {"role": "system", "content": "You are a helpful assistant."},
            {"role": "user", "content": "Hello!"},
        ]

        count = token_counter(model="gpt-3.5-turbo", messages=messages)

        assert isinstance(count, int), "Token count should be an integer"
        assert count > 0, "Should count some tokens"
        # fast_litellm never replaces litellm.token_counter (#56).
        from litellm.litellm_core_utils.token_counter import (
            token_counter as litellm_token_counter,
        )

        assert not hasattr(token_counter, "__wrapped__")
        assert count == litellm_token_counter(model="gpt-3.5-turbo", messages=messages)
        print(f"✓ Counted {count} tokens in messages")


class TestRustModelInfo:
    """Test model info functions (may use Rust lookups)"""

    def test_get_model_info(self):
        """Test getting model info"""
        from litellm import get_model_info

        info = get_model_info("gpt-3.5-turbo")

        assert isinstance(info, dict), "Model info should be a dict"
        assert "max_tokens" in info or "max_input_tokens" in info
        print(f"✓ Got model info with {len(info)} fields")

    def test_get_model_cost(self):
        """Test getting model cost information"""
        from litellm import cost_per_token

        # These should use Rust-accelerated lookups
        result = cost_per_token(
            model="gpt-3.5-turbo", prompt_tokens=100, completion_tokens=50
        )

        # cost_per_token returns a tuple (prompt_cost, completion_cost)
        if isinstance(result, tuple):
            input_cost, output_cost = result
            assert isinstance(input_cost, (int, float))
            assert isinstance(output_cost, (int, float))
            print(
                f"✓ Cost calculation works: input=${input_cost}, output=${output_cost}"
            )
        else:
            assert isinstance(result, (int, float))
            print(f"✓ Cost calculation works: ${result}")

    def test_supports_function_calling(self):
        """Test function calling support check"""
        from litellm import supports_function_calling

        # Should use Rust-accelerated model lookup
        result = supports_function_calling("gpt-3.5-turbo")
        assert isinstance(result, bool)
        print(f"✓ Function calling support check: {result}")


class TestPerformanceMonitoring:
    """Test that performance monitoring captures Rust usage"""

    def test_performance_stats_updated(self):
        """Verify performance stats are being collected"""
        # Get initial stats
        initial_stats = fast_litellm.get_performance_stats()
        print(f"Initial stats: {initial_stats}")

        # Do some operations
        from litellm import token_counter

        for _ in range(5):
            token_counter(
                model="gpt-3.5-turbo",
                messages=[{"role": "user", "content": "test"}],
            )

        # Get updated stats
        updated_stats = fast_litellm.get_performance_stats()
        print(f"Updated stats: {updated_stats}")

        # Stats should be a dict (even if empty)
        assert isinstance(updated_stats, dict)

    def test_export_csv_preserves_component_names(self):
        from fast_litellm._rust import export_performance_data, record_performance

        names = {"a,b", 'say "hi"', '"quoted"', "a\rb", "a\nb", "a\r\nb"}
        for name in names:
            record_performance(name, "count", 1.0)

        data = export_performance_data(format="csv")
        rows = csv.DictReader(io.StringIO(data, newline=""), strict=True)
        assert names <= {row["component"] for row in rows}

    def test_compare_implementations(self):
        """Test implementation comparison"""
        fast_litellm.record_performance("test_rust", "count", 1.0)
        fast_litellm.record_performance("test_python", "count", 2.0)
        comparison = fast_litellm.compare_implementations("test_rust", "test_python")
        assert comparison["speedup"] == 2.0
        print(f"Implementation comparison: {list(comparison.keys())}")


class TestFeatureFlags:
    """Test feature flag system controls Rust usage"""

    def test_check_enabled_features(self):
        """Check which Rust features are enabled"""
        features = [
            "rust_routing",
            "rust_token_counting",
            "rust_rate_limiting",
            "rust_connection_pool",
        ]

        for feature in features:
            enabled = fast_litellm.is_enabled(feature)
            print(f"  {feature}: {'enabled' if enabled else 'disabled'}")
            assert isinstance(enabled, bool)

    def test_feature_status_details(self):
        """Get detailed feature status"""
        status = fast_litellm.get_feature_status()

        assert isinstance(status, dict)
        assert "rust_token_counting" in status

        # Check token counting status
        tc_status = status["rust_token_counting"]
        assert "enabled" in tc_status
        assert "error_count" in tc_status

        print(f"Token counting status: {tc_status}")


class TestLiteLLMCompatibility:
    """Test that LiteLLM still works correctly with Rust acceleration"""

    def test_litellm_basic_imports(self):
        """Verify core LiteLLM imports work"""
        from litellm import completion, embedding

        # All should be importable
        assert completion is not None
        assert embedding is not None
        print("✓ All LiteLLM core functions importable")

    def test_litellm_utils_work(self):
        """Test utility functions"""
        from litellm import get_supported_openai_params

        # Test with a model
        params = get_supported_openai_params(model="gpt-3.5-turbo")
        assert isinstance(params, (list, tuple, set))
        print(f"✓ Supported params: {len(params)} parameters")

    def test_model_list_functions(self):
        """Test model listing functions"""
        from litellm import model_list

        # These should work with Rust acceleration
        models = model_list
        assert isinstance(models, list)
        assert len(models) > 0
        print(f"✓ Model list available: {len(models)} models")


class TestPricingIntegration:
    """Test pricing data loading and lookups"""

    def test_pricing_status_function(self):
        """Verify get_pricing_status returns expected structure"""
        from fast_litellm._rust import get_pricing_status

        status = get_pricing_status()
        assert isinstance(status, dict), "Status should be a dict"

        # Should have these keys
        assert "json_loaded" in status, "Status should have json_loaded key"
        assert "models_loaded" in status, "Status should have models_loaded key"
        assert "lookup_failures" in status, "Status should have lookup_failures key"

        # Values should be the right types
        assert isinstance(status["json_loaded"], bool), "json_loaded should be bool"
        assert isinstance(status["models_loaded"], int), "models_loaded should be int"
        assert isinstance(status["lookup_failures"], int), (
            "lookup_failures should be int"
        )

        print(f"✓ Pricing status: {status}")

    def test_pricing_lookup_known_model(self):
        """Test that known models can be looked up"""
        from fast_litellm._rust import get_pricing_status

        # Look up a known model
        status = get_pricing_status()

        # If JSON is loaded, verify some models are available
        if status["json_loaded"]:
            assert status["models_loaded"] > 0, "Should have loaded some models"
            print(f"✓ Loaded {status['models_loaded']} models from pricing JSON")

    def test_unknown_model_error(self):
        """An unmapped model should raise the expected LiteLLM error"""
        from litellm import exceptions, get_model_info

        # LiteLLM 1.83.7 on Python 3.9 predates ModelNotMappedError.
        expected = getattr(exceptions, "ModelNotMappedError", Exception)
        with pytest.raises(
            expected, match=r"^This model isn't mapped yet\. model=unknown-model-xyz,"
        ) as exc:
            get_model_info("unknown-model-xyz")
        assert type(exc.value) is expected
        if expected is Exception:
            # Older LiteLLM wraps all lookup failures in the same exception.
            cause = exc.value.__context__
            assert type(cause) is ValueError
            assert str(cause).startswith("This model isn't mapped yet.")


if __name__ == "__main__":
    pytest.main([__file__, "-v", "-s"])
