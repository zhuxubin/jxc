import { App, Form, Input, Modal } from 'antd'
import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { changePassword } from '../api/auth'
import { useAuthStore } from '../stores/auth'

export default function ChangePasswordModal({ open, onClose }: { open: boolean; onClose: () => void }) {
  const [form] = Form.useForm()
  const [loading, setLoading] = useState(false)
  const { message } = App.useApp()
  const navigate = useNavigate()
  const logout = useAuthStore((s) => s.logout)

  const submit = async () => {
    let v
    try {
      v = await form.validateFields()
    } catch {
      return
    }
    setLoading(true)
    try {
      await changePassword(v.old_password, v.new_password)
      message.success('密码已修改，请重新登录')
      form.resetFields()
      onClose()
      logout()
      navigate('/login')
    } catch {
      // error message shown by the axios interceptor
    } finally {
      setLoading(false)
    }
  }

  return (
    <Modal title="修改密码" open={open} onOk={submit} onCancel={onClose} confirmLoading={loading} destroyOnHidden>
      <Form form={form} layout="vertical" preserve={false}>
        <Form.Item name="old_password" label="原密码" rules={[{ required: true, message: '请输入原密码' }]}>
          <Input.Password autoComplete="current-password" />
        </Form.Item>
        <Form.Item name="new_password" label="新密码" rules={[
          { required: true, message: '请输入新密码' },
          { min: 6, max: 64, message: '新密码长度为 6-64 位' },
        ]}>
          <Input.Password autoComplete="new-password" />
        </Form.Item>
        <Form.Item name="confirm" label="确认新密码" dependencies={['new_password']} rules={[
          { required: true, message: '请再次输入新密码' },
          ({ getFieldValue }) => ({
            validator: (_, value) =>
              !value || getFieldValue('new_password') === value
                ? Promise.resolve()
                : Promise.reject(new Error('两次输入的新密码不一致')),
          }),
        ]}>
          <Input.Password autoComplete="new-password" />
        </Form.Item>
      </Form>
    </Modal>
  )
}
