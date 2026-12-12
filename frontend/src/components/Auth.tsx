import type { ReactNode } from 'react'
import { usePermission } from '../hooks/usePermission'

export default function Auth({ code, children }: { code: string; children?: ReactNode }) {
  const { hasPerm } = usePermission()
  return hasPerm(code) ? <>{children}</> : null
}
