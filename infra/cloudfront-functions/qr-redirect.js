// /q/{truckId} → 302 /t/{truckId}
// QR 코드에는 짧은 주소를 새기고, 화면 경로가 바뀌어도 이 함수만 고치면 되게 한다.
// 원본까지 가지 않고 엣지에서 바로 응답하므로 S3·API 요청 비용이 들지 않는다.
function handler(event) {
    var uri = event.request.uri;              // 예: /q/truck-01 또는 /q/truck-01/
    var truckId = uri.substring(3).split('/')[0];
    // 트럭 ID 형식이 아니면 404. 이동할 곳은 항상 같은 사이트의 /t/ 아래라 외부로 열린 리다이렉트는 생기지 않는다
    if (!/^[A-Za-z0-9_-]{1,64}$/.test(truckId)) {
        return { statusCode: 404, statusDescription: 'Not Found' };
    }
    return {
        statusCode: 302,
        statusDescription: 'Found',
        headers: {
            location: { value: '/t/' + truckId },
            // 트럭 ID와 화면 경로의 연결이 바뀔 수 있으므로 브라우저·중간 캐시에 남기지 않는다
            'cache-control': { value: 'no-store' }
        }
    };
}
