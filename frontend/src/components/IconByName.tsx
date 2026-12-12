import {
  AppstoreOutlined, DatabaseOutlined, FileTextOutlined, HomeOutlined, InboxOutlined,
  MenuOutlined, RobotOutlined, SettingOutlined, ShoppingCartOutlined, TeamOutlined, UserOutlined,
} from '@ant-design/icons'
import type { ComponentType } from 'react'

const icons: Record<string, ComponentType> = {
  SettingOutlined, UserOutlined, TeamOutlined, MenuOutlined, AppstoreOutlined,
  ShoppingCartOutlined, InboxOutlined, DatabaseOutlined, FileTextOutlined, HomeOutlined,
  RobotOutlined,
}

export const iconNames = Object.keys(icons)

export default function IconByName({ name }: { name?: string | null }) {
  const Icon = name ? icons[name] : undefined
  return Icon ? <Icon /> : null
}
