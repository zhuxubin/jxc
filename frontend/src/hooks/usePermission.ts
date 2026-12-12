import { useAuthStore } from '../stores/auth'

export function usePermission() {
  const me = useAuthStore((s) => s.me)
  const hasPerm = (code: string): boolean => {
    if (!me) return false
    return me.user.is_superuser || me.perms.includes(code)
  }
  return { hasPerm }
}
