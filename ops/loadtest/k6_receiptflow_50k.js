// ReceiptFlow AI — Production Load Test (Target: 50,000+ requests / SLO P95 < 300ms)
// Run: k6 run -e BASE_URL=http://localhost:8000 -e BEARER_TOKEN=dev-admin-token ops/loadtest/k6_receiptflow_50k.js
import http from 'k6/http'
import { check, sleep } from 'k6'

const BASE_URL = __ENV.BASE_URL || 'http://localhost:8000'
const TOKEN = __ENV.BEARER_TOKEN || 'dev-admin-token'

export const options = {
  stages: [
    { duration: '30s', target: 50 },
    { duration: '2m', target: 200 },
    { duration: '1m', target: 500 },
    { duration: '30s', target: 0 },
  ],
  thresholds: {
    http_req_failed: ['rate<0.01'],
    http_req_duration: ['p(95)<300', 'p(99)<750'],
  },
}

const headers = { Authorization: `Bearer ${TOKEN}` }

export default function () {
  const ready = http.get(`${BASE_URL}/health/ready`)
  check(ready, { 'ready 200': (r) => r.status === 200 })

  const list = http.get(`${BASE_URL}/v1/cases?limit=25`, { headers })
  check(list, { 'list cases 200': (r) => r.status === 200 })

  const summary = http.get(`${BASE_URL}/v1/analytics/spend-summary`, { headers })
  check(summary, { 'spend summary 200': (r) => r.status === 200 })

  const ticket = http.post(`${BASE_URL}/v1/events/ticket`, null, { headers })
  check(ticket, { 'sse ticket 200': (r) => r.status === 200 })

  sleep(0.5)
}
