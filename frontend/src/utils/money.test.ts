import { expect, it } from 'vitest'
import { lineAmount, round2, toBaseQty } from './money'

it('round2 处理浮点尾差', () => expect(round2(0.1 + 0.2)).toBe(0.3))
it('lineAmount 保留两位', () => expect(lineAmount(3, 35)).toBe(105))
it('toBaseQty 按换算率换算', () => expect(toBaseQty(2, 6)).toBe(12))
it('toBaseQty 在比率为 0 时按 1 处理', () => expect(toBaseQty(2, 0)).toBe(2))
