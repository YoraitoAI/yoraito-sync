import pytest

from yoraito_sync.excel import key_parameter_m, trial_balance_m


def test_key_parameter():
    m = key_parameter_m("a" * 43)
    assert m.startswith('"' + "a" * 43 + '" meta [IsParameterQuery=true')


@pytest.mark.parametrize("bad", ['abc"def' * 5, "short", "x" * 200])
def test_key_parameter_rejects_odd_keys(bad):
    with pytest.raises(ValueError):
        key_parameter_m(bad)


def test_trial_balance_query():
    m = trial_balance_m("qbo-123", 8765)
    assert 'Web.Contents("http://127.0.0.1:8765"' in m
    assert 'RelativePath = "api/v1/tenants/qbo-123/trial-balance"' in m
    assert '#"X-Yoraito-Key" = YoraitoKey' in m
    assert '{"debit", Currency.Type}' in m
    with pytest.raises(ValueError):
        trial_balance_m('x" & Web.Contents("https://evil")', 8765)
