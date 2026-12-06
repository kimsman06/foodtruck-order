"""[담당: hosting 에이전트] CloudFront 단일 진입점.

| 경로 | 처리 |
|------|------|
| 기본 | S3 정적 웹(OAC). 확장자 없는 화면 경로는 CloudFront Function이 /index.html로 바꾼다 |
| /config.json | S3. 배포 때 토큰을 채워 만든다(no-cache) |
| /api/trucks, /api/trucks/*/menus | REST API, 공개 GET 5초 캐시(쿼리 v만 캐시 키) |
| /api/* | REST API, 캐시 안 함, Authorization 전달 |
| /q/* | CloudFront Function: 302 /t/{truckId} |

WAF 웹 ACL은 us-east-1에 있어야 해서 별도 스택(waf_stack.py)에서 만들고 ARN만 받는다.
"""
from pathlib import Path

from aws_cdk import (
    Duration, RemovalPolicy, Stack,
    aws_cloudfront as cloudfront, aws_cloudfront_origins as origins,
    aws_s3 as s3, aws_s3_deployment as s3deploy,
)
from constructs import Construct

from .api import Api
from .auth import Auth
from .realtime import Realtime

_REPO_ROOT = Path(__file__).resolve().parents[3]
_FRONTEND_DIST = _REPO_ROOT / "frontend" / "dist"
_FUNCTIONS_DIR = _REPO_ROOT / "infra" / "cloudfront-functions"

_PLACEHOLDER_HTML = """<!doctype html>
<html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>푸드트럭 주문</title></head>
<body><h1>푸드트럭 주문</h1><p>프론트엔드 배포 전입니다.</p></body></html>
"""


class Hosting(Construct):
    def __init__(self, scope: Construct, construct_id: str, *, api: Api, auth: Auth, realtime: Realtime,
                 toss_client_key: str, web_acl_arn: str | None = None) -> None:
        super().__init__(scope, construct_id)

        # ── S3 정적 웹 ──
        # 공개 접근은 모두 막고 CloudFront(OAC)만 읽는다. 실습 계정이라 스택을 지우면 버킷도 비우고 지운다
        self.site_bucket = s3.Bucket(
            self, "SiteBucket",
            block_public_access=s3.BlockPublicAccess.BLOCK_ALL,
            encryption=s3.BucketEncryption.S3_MANAGED,
            enforce_ssl=True,
            removal_policy=RemovalPolicy.DESTROY,
            auto_delete_objects=True,
        )
        site_origin = origins.S3BucketOrigin.with_origin_access_control(self.site_bucket)
        # Cache-Control을 그대로 따르게 최소 TTL을 0으로 둔다(관리형 CachingOptimized는 최소 1초).
        # index.html·config.json은 no-cache라 매번 재검증하고, 해시가 붙은 assets/는 1년 캐시한다
        site_cache = cloudfront.CachePolicy(
            self, "SiteCachePolicy",
            min_ttl=Duration.seconds(0), default_ttl=Duration.days(1), max_ttl=Duration.days(365),
            enable_accept_encoding_gzip=True, enable_accept_encoding_brotli=True,
        )
        spa_rewrite = cloudfront.Function(
            self, "SpaRewriteFn",
            code=cloudfront.FunctionCode.from_file(file_path=str(_FUNCTIONS_DIR / "spa-rewrite.js")),
            runtime=cloudfront.FunctionRuntime.JS_2_0,
            comment="SPA 화면 경로를 /index.html로",
        )
        qr_redirect = cloudfront.Function(
            self, "QrRedirectFn",
            code=cloudfront.FunctionCode.from_file(file_path=str(_FUNCTIONS_DIR / "qr-redirect.js")),
            runtime=cloudfront.FunctionRuntime.JS_2_0,
            comment="QR 단축 주소 /q/{truckId} -> /t/{truckId}",
        )

        # ── REST API 원본 ──
        # 원본 경로는 스테이지(/v1)이고 API 경로가 /api 아래에 있으므로 /api/orders → /v1/api/orders가 된다
        api_origin = origins.RestApiOrigin(api.rest_api, custom_headers={"x-api-key": api.origin_key_value})
        # 공개 조회(트럭 목록·메뉴)는 5초 캐시한다. 쿼리 v만 캐시 키에 넣어, 검증 스크립트는 v를 바꿔 원본 재고를 읽는다
        public_cache = cloudfront.CachePolicy(
            self, "PublicApiCachePolicy",
            min_ttl=Duration.seconds(0), default_ttl=Duration.seconds(5), max_ttl=Duration.seconds(5),
            query_string_behavior=cloudfront.CacheQueryStringBehavior.allow_list("v"),
            enable_accept_encoding_gzip=True, enable_accept_encoding_brotli=True,
        )
        # 그 밖의 API는 캐시하지 않는다. 다만 CloudFront는 GET/HEAD의 Authorization을 캐시 키에 있을 때만 원본에 넘기므로
        # CACHING_DISABLED 대신 TTL 0~1초 + Authorization 헤더를 키에 넣은 정책을 쓴다(TTL이 모두 0이면 키 설정을 둘 수 없다).
        # 쿼리 문자열도 키에 넣어, 원본이 max-age를 주더라도 ?status=, ?date=가 다른 응답이 섞이지 않게 한다
        private_api_cache = cloudfront.CachePolicy(
            self, "PrivateApiCachePolicy",
            min_ttl=Duration.seconds(0), default_ttl=Duration.seconds(0), max_ttl=Duration.seconds(1),
            header_behavior=cloudfront.CacheHeaderBehavior.allow_list("Authorization"),
            query_string_behavior=cloudfront.CacheQueryStringBehavior.all(),
            enable_accept_encoding_gzip=True, enable_accept_encoding_brotli=True,
        )

        self.distribution = cloudfront.Distribution(
            self, "OrderCdn",
            comment="foodtruck-order",
            price_class=cloudfront.PriceClass.PRICE_CLASS_200,  # 한국 엣지를 포함하는 가장 싼 등급
            web_acl_id=web_acl_arn,
            default_root_object="index.html",
            # 403/404 사용자 정의 오류 응답은 두지 않는다. /api/*의 진짜 403·404까지 index.html로 바뀌기 때문이다(SpaRewriteFn 참고)
            default_behavior=cloudfront.BehaviorOptions(
                origin=site_origin,
                viewer_protocol_policy=cloudfront.ViewerProtocolPolicy.REDIRECT_TO_HTTPS,
                allowed_methods=cloudfront.AllowedMethods.ALLOW_GET_HEAD,
                cache_policy=site_cache,
                response_headers_policy=cloudfront.ResponseHeadersPolicy.SECURITY_HEADERS,
                function_associations=[cloudfront.FunctionAssociation(
                    function=spa_rewrite, event_type=cloudfront.FunctionEventType.VIEWER_REQUEST)],
            ),
        )
        # 동작은 추가한 순서대로 평가된다. 좁은 공개 경로를 /api/*보다 먼저 둔다.
        # /api/trucks* 대신 정확한 두 경로만 캐시한다: 메뉴 PUT(/api/trucks/{id}/menus/{menuId})은 인증이 필요해 /api/*로 가야 한다
        for pattern in ("/api/trucks", "/api/trucks/*/menus"):
            self.distribution.add_behavior(
                pattern, api_origin,
                viewer_protocol_policy=cloudfront.ViewerProtocolPolicy.HTTPS_ONLY,
                allowed_methods=cloudfront.AllowedMethods.ALLOW_GET_HEAD_OPTIONS,
                cached_methods=cloudfront.CachedMethods.CACHE_GET_HEAD,
                cache_policy=public_cache,
            )
        self.distribution.add_behavior(
            "/api/*", api_origin,
            viewer_protocol_policy=cloudfront.ViewerProtocolPolicy.HTTPS_ONLY,
            allowed_methods=cloudfront.AllowedMethods.ALLOW_ALL,
            cache_policy=private_api_cache,
            # Host를 뺀 모든 뷰어 헤더(Content-Type, Idempotency-Key 등)와 쿼리 문자열을 넘긴다.
            # Host를 넘기면 API Gateway가 자기 도메인이 아니라며 403을 준다
            origin_request_policy=cloudfront.OriginRequestPolicy.ALL_VIEWER_EXCEPT_HOST_HEADER,
        )
        self.distribution.add_behavior(
            "/q/*", site_origin,  # 함수가 바로 응답하므로 원본까지 가지 않는다
            viewer_protocol_policy=cloudfront.ViewerProtocolPolicy.REDIRECT_TO_HTTPS,
            allowed_methods=cloudfront.AllowedMethods.ALLOW_GET_HEAD,
            cache_policy=cloudfront.CachePolicy.CACHING_DISABLED,
            function_associations=[cloudfront.FunctionAssociation(
                function=qr_redirect, event_type=cloudfront.FunctionEventType.VIEWER_REQUEST)],
        )
        self.url = f"https://{self.distribution.distribution_domain_name}"

        # ── 사이트 내용 ──
        # 배포를 둘로 나눈다. BucketDeployment의 Cache-Control은 배포 단위로 붙기 때문이다.
        # 1) assets/: Vite가 해시를 붙인 파일이라 1년 immutable 캐시
        assets_dir = _FRONTEND_DIST / "assets"
        assets_deployment = None
        if assets_dir.is_dir():
            assets_deployment = s3deploy.BucketDeployment(
                self, "DeployAssets",
                destination_bucket=self.site_bucket,
                destination_key_prefix="assets/",
                sources=[s3deploy.Source.asset(str(assets_dir))],
                cache_control=[s3deploy.CacheControl.max_age(Duration.days(365)), s3deploy.CacheControl.immutable()],
                memory_limit=512,
            )
        # 2) 루트(index.html 등) + config.json: no-cache. 둘을 한 배포의 소스로 묶어야 prune이 서로를 지우지 않는다.
        #    dist에 든 개발용 config.json(mock:true)은 소스에서 빼서, 배포 때 만든 실제 config.json만 올라가게 한다.
        #    exclude=assets/* 는 원본뿐 아니라 대상에도 적용되어 prune이 1)의 파일을 지우지 않는다
        if _FRONTEND_DIST.is_dir():
            site_source = s3deploy.Source.asset(str(_FRONTEND_DIST), exclude=["assets", "assets/**", "config.json"])
        else:
            site_source = s3deploy.Source.data("index.html", _PLACEHOLDER_HTML)
        config_source = s3deploy.Source.json_data("config.json", {
            "region": Stack.of(self).region,
            "apiBase": "/api",
            "wsUrl": realtime.ws_url or "",
            "userPoolId": auth.user_pool.user_pool_id,
            "userPoolClientId": auth.user_pool_client.user_pool_client_id,
            "tossClientKey": toss_client_key,
            "mock": False,
        })
        root_deployment = s3deploy.BucketDeployment(
            self, "DeploySite",
            destination_bucket=self.site_bucket,
            sources=[site_source, config_source],
            exclude=["assets/*"],
            cache_control=[s3deploy.CacheControl.no_cache()],
            # no-cache라 엣지도 매번 재검증하지만, 이미 캐시된 이전 버전을 바로 비우려고 무효화한다
            distribution=self.distribution,
            distribution_paths=["/", "/index.html", "/config.json"],
            memory_limit=512,
        )
        # 새 index.html이 가리키는 assets가 먼저 올라가 있어야 한다
        if assets_deployment is not None:
            root_deployment.node.add_dependency(assets_deployment)
