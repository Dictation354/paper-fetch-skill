from __future__ import annotations

import unittest

from tests.provider_benchmark_samples import iter_provider_benchmark_samples


class RegressionSampleTests(unittest.TestCase):
    def test_provider_benchmark_samples_are_post_2020(self) -> None:
        for sample in iter_provider_benchmark_samples():
            with self.subTest(provider=sample.provider):
                self.assertGreaterEqual(sample.year, 2020)


if __name__ == "__main__":
    unittest.main()


def test_capture_url_matching_preserves_non_signature_identity():
    from tests.support.acquired_publisher_inputs import capture_url_identity

    base = "https://cdn.example/image?id=one&size=large&empty=&Signature=old"
    renewed = base.replace("Signature=old", "Signature=new")
    assert capture_url_identity(base) != capture_url_identity(renewed)
    assert capture_url_identity(base, provider="plos") != capture_url_identity(
        renewed, provider="plos"
    )
    for provider, cdn in (
        ("acs", "acs"),
        ("aip", "aipp"),
        ("oxfordacademic", "oup"),
        ("royalsocietypublishing", "trs"),
    ):
        assert capture_url_identity(base, provider=provider) == base
        signed = base.replace("cdn.example", cdn + ".silverchair-cdn.com")
        renewed = signed.replace("Signature=old", "Signature=new")
        expected = capture_url_identity(signed, provider=provider)
        assert expected == capture_url_identity(renewed, provider=provider)
        for changed in (
            signed.replace("id=one", "id=two"),
            signed.replace("large", "small"),
            signed.replace("&empty=", ""),
        ):
            assert expected != capture_url_identity(changed, provider=provider)
