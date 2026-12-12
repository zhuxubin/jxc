import dayjs from 'dayjs'
import { describe, expect, it } from 'vitest'
import { withMissingRoles } from './UserForm'

describe('withMissingRoles', () => {
  it('adds a labelled option for assigned roles missing from options', () => {
    const r = withMissingRoles([{ label: 'A', value: 1 }], [1, 5])
    expect(r).toEqual([{ label: 'A', value: 1 }, { label: '角色#5（已停用）', value: 5 }])
  })
})

describe('UTC timestamps', () => {
  it('dayjs parses ISO with offset as the correct instant', () => {
    expect(dayjs('2026-12-11T00:00:00Z').valueOf()).toBe(Date.UTC(2026, 11, 11))
    expect(dayjs('2026-12-11T00:00:00+00:00').valueOf()).toBe(Date.UTC(2026, 11, 11))
  })
})
