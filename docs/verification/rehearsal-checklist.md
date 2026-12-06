# 부하 시연 리허설 확인 항목 (12/8 오전)

- [ ] `scripts/reset_demo.py` dry-run 결과를 cloud-orch에 보고한 뒤 실제 정리(`--apply`)
- [ ] 시연 트럭 `truck-demo` 메뉴·재고 확인(`GET /api/trucks/truck-demo/menus`)
- [ ] **truck-demo 주문 숫자가 화면에 실제로 올라가는지**: 사업자 보드(truck-demo 사업자), 운영자 실시간 현황(`GET /api/admin/live`), Athena 통계(`GET /api/admin/stats`, 몇 분 지연)
- [ ] 다른 트럭 보드·통계에는 시험 주문이 보이지 않는지
- [ ] L-3 전에 WAF 한도 올리기 → L-3 → 원래 값으로 되돌린 뒤 L-5
- [ ] 시연용 CloudWatch 대시보드에서 API 지연(p50/p99), 4xx/5xx, Lambda 동시 실행·스로틀, Saga 성공/실패, WAF 차단이 움직이는지
- [ ] 결과 JSON이 `docs/verification/load/`에 남는지
