import pytest
from django.test import RequestFactory

from core.services.client_address import client_address, client_network_key


def _request(remote="198.51.100.7", forwarded=None):
    headers = {} if forwarded is None else {"HTTP_X_FORWARDED_FOR": forwarded}
    return RequestFactory().get("/", REMOTE_ADDR=remote, **headers)


def test_behind_the_proxy_only_the_entry_the_proxy_added_counts(settings):
    settings.IP_FROM_XFF = True

    assert client_address(_request(forwarded="203.0.113.9")) == "203.0.113.9"
    assert client_address(_request(forwarded="1.1.1.1, 2.2.2.2 , 203.0.113.9")) == "203.0.113.9"
    assert client_address(_request(forwarded=None)) == "198.51.100.7"


def test_without_a_proxy_the_forwarded_header_is_ignored(settings):
    settings.IP_FROM_XFF = False

    assert client_address(_request(forwarded="203.0.113.9")) == "198.51.100.7"


@pytest.mark.parametrize(
    ("one", "other"),
    [
        ("203.0.113.9", "::ffff:203.0.113.9"),
        ("2001:db8:1:2::1", "2001:0db8:0001:0002:ffff:ffff:ffff:ffff"),
        ("2001:DB8::42", "2001:db8:0:0:0:0:0:42"),
        ("fe80::1%eth0", "fe80::2"),
    ],
)
def test_one_network_has_one_key(settings, one, other):
    settings.IP_FROM_XFF = False

    assert client_network_key(_request(one)) == client_network_key(_request(other))


@pytest.mark.parametrize(
    ("one", "other"),
    [
        ("203.0.113.9", "203.0.113.10"),
        ("2001:db8:1:2::1", "2001:db8:1:3::1"),
        ("not an address", "another text"),
        ("", "203.0.113.9"),
    ],
)
def test_different_networks_have_different_keys(settings, one, other):
    settings.IP_FROM_XFF = False

    assert client_network_key(_request(one)) != client_network_key(_request(other))


def test_the_key_does_not_hold_the_address_and_depends_on_the_secret(settings):
    settings.IP_FROM_XFF = False
    key = client_network_key(_request("203.0.113.9"))

    assert "203.0.113.9" not in key and len(key) == 64
    settings.SECRET_KEY = "another-secret"
    assert client_network_key(_request("203.0.113.9")) != key
