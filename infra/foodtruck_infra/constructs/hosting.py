"""[담당: hosting 에이전트] CloudFront 단일 진입점. 지금은 기존 API 전용 배포를 그대로 옮겨 두었다.

S3 정적 웹(OAC), /api/* 경로, /q/* CloudFront Function, SPA 오류 응답, config.json, WAF를 이 파일에 만든다.
"""
from aws_cdk import Duration, aws_cloudfront as cloudfront, aws_cloudfront_origins as origins
from constructs import Construct

from .api import Api
from .auth import Auth
from .realtime import Realtime


class Hosting(Construct):
    def __init__(self, scope: Construct, construct_id: str, *, api: Api, auth: Auth, realtime: Realtime,
                 toss_client_key: str, web_acl_arn: str | None = None) -> None:
        super().__init__(scope, construct_id)
        api_origin = origins.RestApiOrigin(api.rest_api, custom_headers={"x-api-key": api.origin_key_value})
        # 메뉴 조회는 짧게 캐시한다. 쿼리 문자열 v를 캐시 키에 넣어, 검증 스크립트는 v를 바꿔 원본 재고를 읽는다
        menu_cache = cloudfront.CachePolicy(
            self, "MenuCachePolicy",
            default_ttl=Duration.seconds(5), min_ttl=Duration.seconds(0), max_ttl=Duration.seconds(10),
            query_string_behavior=cloudfront.CacheQueryStringBehavior.allow_list("v"),
        )
        self.distribution = cloudfront.Distribution(
            self, "OrderCdn",
            comment="foodtruck-order",
            price_class=cloudfront.PriceClass.PRICE_CLASS_200,  # 한국 엣지를 포함하는 가장 싼 등급
            web_acl_id=web_acl_arn,
            default_behavior=cloudfront.BehaviorOptions(
                origin=api_origin,
                viewer_protocol_policy=cloudfront.ViewerProtocolPolicy.HTTPS_ONLY,
                allowed_methods=cloudfront.AllowedMethods.ALLOW_ALL,
                cache_policy=cloudfront.CachePolicy.CACHING_DISABLED,
                origin_request_policy=cloudfront.OriginRequestPolicy.ALL_VIEWER_EXCEPT_HOST_HEADER,
            ),
            additional_behaviors={
                "/trucks/*": cloudfront.BehaviorOptions(
                    origin=api_origin,
                    viewer_protocol_policy=cloudfront.ViewerProtocolPolicy.HTTPS_ONLY,
                    allowed_methods=cloudfront.AllowedMethods.ALLOW_ALL,  # 메뉴 설정(PUT)도 이 경로로 간다
                    cached_methods=cloudfront.CachedMethods.CACHE_GET_HEAD,
                    cache_policy=menu_cache,
                    origin_request_policy=cloudfront.OriginRequestPolicy.ALL_VIEWER_EXCEPT_HOST_HEADER,
                ),
            },
        )
        self.url = f"https://{self.distribution.distribution_domain_name}"
