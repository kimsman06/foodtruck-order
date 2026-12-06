// SPA 화면 경로(/t/abc, /orders/123, /owner 등)를 /index.html로 바꾼다.
// 배포 전체의 403/404 사용자 정의 오류 응답을 쓰지 않는 이유: 그 설정은 /api/*의 진짜 403·404까지
// index.html로 바꿔 버린다. 이 함수는 기본 동작(S3)에만 붙으므로 API 응답에는 영향이 없다.
function handler(event) {
    var request = event.request;
    var uri = request.uri;
    var last = uri.substring(uri.lastIndexOf('/') + 1);
    // 마지막 경로 조각에 점이 없으면 화면 경로로 본다. /config.json, /assets/index-abc.js, /favicon.ico는 그대로 둔다
    if (last.indexOf('.') === -1) {
        request.uri = '/index.html';
    }
    return request;
}
