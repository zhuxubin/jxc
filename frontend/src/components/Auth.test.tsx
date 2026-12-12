import { render, screen } from '@testing-library/react'
import { beforeEach, describe, expect, it } from 'vitest'
import { useAuthStore } from '../stores/auth'
import Auth from './Auth'

describe('Auth', () => {
  beforeEach(() => useAuthStore.setState({ token: null, me: null }))

  it('hides children without perm', () => {
    useAuthStore.setState({
      me: { user: { id: 1, username: 'u', nickname: 'U', is_superuser: false }, perms: [], menus: [] },
    })
    render(<Auth code="x"><button>删</button></Auth>)
    expect(screen.queryByText('删')).toBeNull()
  })

  it('shows children with perm', () => {
    useAuthStore.setState({
      me: { user: { id: 1, username: 'u', nickname: 'U', is_superuser: false }, perms: ['x'], menus: [] },
    })
    render(<Auth code="x"><button>删</button></Auth>)
    expect(screen.getByText('删')).toBeInTheDocument()
  })
})
