import { CREDIT_PERIOD_DAYS } from './api'

export function CreditTermOptions({ maximum }: { maximum: number }) {
  return <>{Array.from({ length: maximum }, (_, index) => {
    const count = index + 1
    return <option key={count} value={count}>
      {count} {count === 1 ? 'cuota' : 'cuotas'} ({count * CREDIT_PERIOD_DAYS} días)
    </option>
  })}</>
}
