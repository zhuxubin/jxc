import { PageContainer } from '@ant-design/pro-components'
import { Card } from 'antd'
import ChatConversation from '../../components/ChatConversation'

export default function Page() {
  return (
    <PageContainer>
      <Card
        style={{ display: 'flex', flexDirection: 'column', height: 'calc(100vh - 208px)' }}
        styles={{ body: { display: 'flex', flexDirection: 'column', flex: 1, minHeight: 0, padding: 16 } }}
      >
        <ChatConversation />
      </Card>
    </PageContainer>
  )
}
