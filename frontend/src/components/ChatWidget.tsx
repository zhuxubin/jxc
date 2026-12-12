import { CloseOutlined, RobotOutlined } from '@ant-design/icons'
import { Button, Card } from 'antd'
import { useRef, useState } from 'react'
import { useLocation } from 'react-router-dom'
import { usePermission } from '../hooks/usePermission'
import ChatConversation from './ChatConversation'

const MIN_WIDTH = 360
const MIN_HEIGHT = 320
const DEFAULT_WIDTH = 480
const DEFAULT_HEIGHT = 640
const EDGE_GAP = 24
const FAB_SIZE = 56
const FAB_BOTTOM = 96
const PANEL_BOTTOM = FAB_BOTTOM + FAB_SIZE + 16

export default function ChatWidget() {
  const { hasPerm } = usePermission()
  const { pathname } = useLocation()
  const [open, setOpen] = useState(false)
  const [size, setSize] = useState({ width: DEFAULT_WIDTH, height: DEFAULT_HEIGHT })
  const dragStart = useRef<{ x: number; y: number; w: number; h: number } | null>(null)

  if (!hasPerm('chat:chat:list') || pathname === '/chat') return null

  const startResize = (e: React.PointerEvent<HTMLDivElement>) => {
    e.preventDefault()
    dragStart.current = { x: e.clientX, y: e.clientY, w: size.width, h: size.height }

    const onMove = (ev: PointerEvent) => {
      const start = dragStart.current
      if (!start) return
      setSize({
        width: Math.max(MIN_WIDTH, Math.min(start.w + ev.clientX - start.x, window.innerWidth - EDGE_GAP * 2)),
        height: Math.max(MIN_HEIGHT, Math.min(start.h + ev.clientY - start.y, window.innerHeight - PANEL_BOTTOM - EDGE_GAP)),
      })
    }
    const onUp = () => {
      dragStart.current = null
      window.removeEventListener('pointermove', onMove)
      window.removeEventListener('pointerup', onUp)
    }
    window.addEventListener('pointermove', onMove)
    window.addEventListener('pointerup', onUp)
  }

  return (
    <>
      {open && (
        <div
          data-testid="chat-widget-panel"
          style={{
            position: 'fixed',
            right: EDGE_GAP,
            bottom: PANEL_BOTTOM,
            width: size.width,
            height: size.height,
            maxWidth: `calc(100vw - ${EDGE_GAP * 2}px)`,
            maxHeight: `calc(100vh - ${PANEL_BOTTOM + EDGE_GAP}px)`,
            display: 'flex',
            flexDirection: 'column',
            background: '#fff',
            borderRadius: 8,
            boxShadow: '0 6px 24px rgba(0, 0, 0, 0.18)',
            overflow: 'hidden',
            zIndex: 1100,
          }}
        >
          <Card
            title="智能助手"
            variant="borderless"
            extra={
              <Button
                type="text"
                size="small"
                aria-label="关闭智能助手"
                icon={<CloseOutlined />}
                onClick={() => setOpen(false)}
              />
            }
            style={{ width: '100%', height: '100%', display: 'flex', flexDirection: 'column' }}
            styles={{
              header: { flex: 'none' },
              body: { display: 'flex', flexDirection: 'column', flex: 1, minHeight: 0, padding: 12 },
            }}
          >
            <ChatConversation />
          </Card>
          <div
            role="separator"
            aria-label="调整窗口大小"
            onPointerDown={startResize}
            style={{
              position: 'absolute',
              right: 0,
              bottom: 0,
              width: 18,
              height: 18,
              cursor: 'nwse-resize',
              zIndex: 2,
              color: 'rgba(0, 0, 0, 0.3)',
            }}
          >
            <svg width="18" height="18" viewBox="0 0 18 18" aria-hidden="true">
              <path d="M17 7L7 17M17 12l-5 5" stroke="currentColor" strokeWidth="1.5" fill="none" />
            </svg>
          </div>
        </div>
      )}
      <Button
        type="primary"
        shape="circle"
        size="large"
        aria-label={open ? '收起智能助手' : '打开智能助手'}
        icon={<RobotOutlined />}
        onClick={() => setOpen((v) => !v)}
        style={{
          position: 'fixed',
          right: EDGE_GAP,
          bottom: FAB_BOTTOM,
          width: FAB_SIZE,
          height: FAB_SIZE,
          zIndex: 1101,
          boxShadow: '0 4px 16px rgba(0, 0, 0, 0.2)',
        }}
      />
    </>
  )
}
