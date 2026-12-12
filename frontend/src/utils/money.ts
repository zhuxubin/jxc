/** 金额保留两位小数，规避浮点尾差。 */
export function round2(n: number): number {
  return Math.round((n + Number.EPSILON) * 100) / 100
}

/** 行金额 = 数量 × 单价，保留两位。 */
export function lineAmount(qty: number, unitPrice: number): number {
  return round2(qty * unitPrice)
}

/** 采购单位数量换算为基本单位数量，换算率 <= 0 时按 1 处理。 */
export function toBaseQty(qty: number, ratio: number): number {
  return round2(qty * (ratio > 0 ? ratio : 1))
}
