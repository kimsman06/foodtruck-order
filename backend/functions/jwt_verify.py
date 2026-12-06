"""Cognito ID 토큰(RS256) 검증. 표준 라이브러리만 쓴다.

Lambda 코드 묶음에 PyJWT·cryptography 같은 네이티브 의존성을 넣지 않으려고 RSA 서명 검증(PKCS#1 v1.5 + SHA-256)을
직접 한다. 검증 자체는 공개 키 연산(pow(sig, e, n))이라 상수 시간일 필요가 없고, 마지막 비교만 compare_digest로 한다.

로컬 자가 점검: `python3 backend/functions/jwt_verify.py` (openssl로 임시 키를 만들어 서명·검증해 본다)
"""
import base64
import hashlib
import hmac
import json
import time
import urllib.request

# SHA-256 DigestInfo(DER) 접두사. RFC 8017 9.2 주 1
_SHA256_PREFIX = bytes.fromhex("3031300d060960864801650304020105000420")
# 서버 시계 차이를 조금 허용한다. 만료 직후 토큰을 몇 초 더 받아도 위험이 크지 않다
_LEEWAY_SECONDS = 30
# 키 교체로 모르는 kid가 오면 JWKS를 다시 받는데, 위조 토큰으로 매번 다시 받게 되지 않게 간격을 둔다
_REFETCH_INTERVAL = 60

_jwks_cache: dict[str, dict] = {}  # jwks URL → {"keys": {kid: (n, e)}, "fetched": ts}


class InvalidToken(Exception):
    pass


def _b64url(data: str) -> bytes:
    return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4))


def _b64url_int(data: str) -> int:
    return int.from_bytes(_b64url(data), "big")


def issuer(region: str, user_pool_id: str) -> str:
    return f"https://cognito-idp.{region}.amazonaws.com/{user_pool_id}"


def _parse_jwks(doc: dict) -> dict:
    return {k["kid"]: (_b64url_int(k["n"]), _b64url_int(k["e"]))
            for k in doc.get("keys", []) if k.get("kty") == "RSA" and k.get("kid")}


def _fetch_jwks(url: str) -> dict:
    with urllib.request.urlopen(url, timeout=3) as res:  # noqa: S310 - 고정된 Cognito https 주소만 연다
        return _parse_jwks(json.loads(res.read()))


def _key_for(kid: str, url: str) -> tuple[int, int]:
    # Lambda 실행 환경이 살아 있는 동안 모듈 범위 캐시를 재사용해 연결마다 JWKS를 받지 않는다
    entry = _jwks_cache.get(url)
    now = time.time()
    if entry is None or (kid not in entry["keys"] and now - entry["fetched"] > _REFETCH_INTERVAL):
        entry = {"keys": _fetch_jwks(url), "fetched": now}
        _jwks_cache[url] = entry
    try:
        return entry["keys"][kid]
    except KeyError:
        raise InvalidToken("알 수 없는 kid") from None


def rsa_sha256_verify(message: bytes, signature: bytes, n: int, e: int) -> bool:
    """RSASSA-PKCS1-v1_5 + SHA-256 서명 검증(RFC 8017 8.2.2)."""
    k = (n.bit_length() + 7) // 8
    if len(signature) != k:
        return False
    s = int.from_bytes(signature, "big")
    if s >= n:
        return False
    em = pow(s, e, n).to_bytes(k, "big")
    t = _SHA256_PREFIX + hashlib.sha256(message).digest()
    if k < len(t) + 11:  # 채움 바이트(0xFF)가 최소 8개는 있어야 한다
        return False
    expected = b"\x00\x01" + b"\xff" * (k - len(t) - 3) + b"\x00" + t
    return hmac.compare_digest(em, expected)


def verify_id_token(token: str, *, region: str, user_pool_id: str, client_id: str,
                    jwks: dict | None = None, now: float | None = None) -> dict:
    """서명·발급자·대상·토큰 종류·만료를 확인하고 클레임을 돌려준다. 실패하면 InvalidToken.

    jwks: {kid: (n, e)}를 직접 넘기면 네트워크를 쓰지 않는다(자가 점검용).
    """
    try:
        header_b64, payload_b64, sig_b64 = token.split(".")
        header = json.loads(_b64url(header_b64))
        claims = json.loads(_b64url(payload_b64))
        signature = _b64url(sig_b64)
    except (ValueError, AttributeError) as err:
        raise InvalidToken("형식이 잘못된 토큰") from err

    # alg를 토큰이 고르게 두면 "none"이나 HS256 혼동 공격이 된다. RS256만 받는다
    if header.get("alg") != "RS256" or not header.get("kid"):
        raise InvalidToken("지원하지 않는 알고리즘")
    iss = issuer(region, user_pool_id)
    if jwks is not None:
        if header["kid"] not in jwks:
            raise InvalidToken("알 수 없는 kid")
        n, e = jwks[header["kid"]]
    else:
        n, e = _key_for(header["kid"], f"{iss}/.well-known/jwks.json")
    if not rsa_sha256_verify(f"{header_b64}.{payload_b64}".encode(), signature, n, e):
        raise InvalidToken("서명 불일치")

    if claims.get("iss") != iss:
        raise InvalidToken("발급자 불일치")
    # 액세스 토큰에는 aud가 없고 client_id만 있다. ID 토큰만 받기로 했으므로 둘 다 확인한다
    if claims.get("token_use") != "id":
        raise InvalidToken("ID 토큰이 아님")
    if claims.get("aud") != client_id:
        raise InvalidToken("대상 불일치")
    now = time.time() if now is None else now
    exp = claims.get("exp")
    if not isinstance(exp, (int, float)) or exp + _LEEWAY_SECONDS < now:
        raise InvalidToken("만료된 토큰")
    return claims


def _selftest() -> None:
    """openssl로 임시 RSA 키를 만들고 토큰을 서명해 검증 경로를 확인한다."""
    import subprocess
    import tempfile
    from pathlib import Path

    def enc(obj) -> str:
        raw = obj if isinstance(obj, bytes) else json.dumps(obj, separators=(",", ":")).encode()
        return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()

    with tempfile.TemporaryDirectory() as tmp:
        key = Path(tmp) / "k.pem"
        subprocess.run(["openssl", "genrsa", "-out", str(key), "2048"], check=True, capture_output=True)
        modulus = subprocess.run(["openssl", "rsa", "-in", str(key), "-noout", "-modulus"], check=True,
                                 capture_output=True, text=True).stdout.strip().split("=", 1)[1]
        jwks = {"k1": (int(modulus, 16), 65537)}

        def sign(header, claims) -> str:
            signing_input = f"{enc(header)}.{enc(claims)}"
            sig = subprocess.run(["openssl", "dgst", "-sha256", "-sign", str(key)], input=signing_input.encode(),
                                 check=True, capture_output=True).stdout
            return f"{signing_input}.{enc(sig)}"

        region, pool, client = "ap-northeast-2", "ap-northeast-2_TEST", "client123"
        now = time.time()
        good = {"sub": "u1", "iss": issuer(region, pool), "aud": client, "token_use": "id", "exp": now + 3600,
                "cognito:groups": ["owners"], "custom:truckId": "t1"}
        hdr = {"alg": "RS256", "kid": "k1"}
        kw = {"region": region, "user_pool_id": pool, "client_id": client, "jwks": jwks, "now": now}

        assert verify_id_token(sign(hdr, good), **kw)["sub"] == "u1"
        token = sign(hdr, good)
        h, p, s = token.split(".")
        cases = {
            "변조된 본문": f"{h}.{enc({**good, 'sub': 'u2'})}.{s}",
            "만료": sign(hdr, {**good, "exp": now - 3600}),
            "다른 대상": sign(hdr, {**good, "aud": "other"}),
            "다른 발급자": sign(hdr, {**good, "iss": issuer(region, "other")}),
            "액세스 토큰": sign(hdr, {**good, "token_use": "access"}),
            "alg none": f"{enc({'alg': 'none', 'kid': 'k1'})}.{p}.",
            "모르는 kid": sign({"alg": "RS256", "kid": "k2"}, good),
            "형식 오류": "abc",
        }
        for name, bad in cases.items():
            try:
                verify_id_token(bad, **kw)
            except InvalidToken:
                continue
            raise AssertionError(f"거부해야 하는데 통과: {name}")
    print("jwt_verify 자가 점검 통과")


if __name__ == "__main__":
    _selftest()
