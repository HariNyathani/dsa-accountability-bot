from utils.upstream_retry import retry_delay


def test_bounded_metadata_backoff():
    assert [retry_delay(503, None, i) for i in range(3)] == [1, 2, None]
    assert retry_delay(429, "12", 0) == 12
    assert retry_delay(429, "90", 1) is None
    assert retry_delay(429, "invalid", 0) is None
    assert retry_delay(403, None, 0) is None
