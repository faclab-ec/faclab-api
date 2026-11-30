from passlib.context import CryptContext

from src.auth.infra.password_hasher import BcryptPasswordHasher

# Plain bcrypt, the scheme before S9.4
bcrypt = CryptContext(schemes=["bcrypt"])


def test_hash_and_verify_success():
    hasher = BcryptPasswordHasher()
    hashed = hasher.hash("mysecretpassword")
    assert hasher.verify("mysecretpassword", hashed) is True


def test_verify_wrong_password_returns_false():
    hasher = BcryptPasswordHasher()
    hashed = hasher.hash("correctpassword")
    assert hasher.verify("wrongpassword", hashed) is False


def test_hash_produces_different_results():
    hasher = BcryptPasswordHasher()
    hash1 = hasher.hash("samepassword")
    hash2 = hasher.hash("samepassword")
    assert hash1 != hash2


def test_verify_dummy_spends_a_bcrypt_check_without_a_user():
    hasher = BcryptPasswordHasher()

    assert hasher.verify_dummy("anything") is None
    # The dummy hash is a real one, computed once
    assert hasher._dummy_hash.startswith("$bcrypt-sha256$")
    assert hasher._dummy_hash is hasher._dummy_hash


def test_every_byte_of_a_long_password_counts():
    # bcrypt alone only reads 72 bytes (S9.4, ASVS 6.2.8)
    hasher = BcryptPasswordHasher()
    password = "a" * 72 + "b"
    hashed = hasher.hash(password)

    assert hashed.startswith("$bcrypt-sha256$")
    assert hasher.verify(password, hashed) is True
    assert hasher.verify("a" * 72 + "c", hashed) is False
    assert hasher.verify("a" * 72, hashed) is False


def test_a_plain_bcrypt_hash_still_works_and_is_replaced():
    hasher = BcryptPasswordHasher()
    legacy = bcrypt.hash("Old-Password-1")

    assert hasher.verify_and_update("Wrong-Password-1", legacy) == (False, None)
    valid, new_hash = hasher.verify_and_update("Old-Password-1", legacy)
    assert valid is True
    assert new_hash is not None and new_hash.startswith("$bcrypt-sha256$")
    assert hasher.verify("Old-Password-1", new_hash) is True


def test_a_plain_bcrypt_hash_never_compares_a_truncated_password():
    hasher = BcryptPasswordHasher()
    legacy = bcrypt.hash("a" * 72)

    # Plain bcrypt would accept it: the first 72 bytes are the same
    assert bcrypt.verify("a" * 72 + "zzz", legacy) is True
    assert hasher.verify_and_update("a" * 72 + "zzz", legacy) == (False, None)
