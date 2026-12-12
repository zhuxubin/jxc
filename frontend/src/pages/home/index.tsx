import { PageContainer } from '@ant-design/pro-components'
import { Card } from 'antd'
import { useAuthStore } from '../../stores/auth'

export default function Home() {
  const nickname = useAuthStore((s) => s.me?.user.nickname)
  return (
    <PageContainer>
      <Card>欢迎，{nickname}</Card>
    </PageContainer>
  )
}
