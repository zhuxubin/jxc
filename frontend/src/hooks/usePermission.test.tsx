import { renderHook } from '@testing-library/react'
import { beforeEach, describe, expect, it } from 'vitest'
import { useAuthStore } from '../stores/auth'
import { usePermission } from './usePermission'
import type { Me } from '../types'

const mkMe = (is_superuser: boolean, perms: string[]): Me => ({
  user: { id: 1, username: 'u', nickname: 'U', is_superuser },
  perms,
  menus: [],
})

describe('usePermission', () => {
  beforeEach(() => useAuthStore.setState({ token: null, me: null }))

  it('superuser has every perm', () => {
    useAuthStore.setState({ me: mkMe(true, []) })
    const { result } = renderHook(() => usePermission())
    expect(result.current.hasPerm('x')).toBe(true)
  })

  it('normal user checks perms', () => {
    useAuthStore.setState({ me: mkMe(false, ['a:b:c']) })
    const { result } = renderHook(() => usePermission())
    expect(result.current.hasPerm('a:b:c')).toBe(true)
    expect(result.current.hasPerm('x')).toBe(false)
  })

  it('no me means no perm', () => {
    const { result } = renderHook(() => usePermission())
    expect(result.current.hasPerm('x')).toBe(false)
  })
})
