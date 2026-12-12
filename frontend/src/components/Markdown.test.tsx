import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import Markdown from './Markdown'

describe('Markdown', () => {
  it('renders headings and emphasis instead of raw markers', () => {
    const { container } = render(<Markdown content={'### 订单总数汇总\n\n共 **5 笔**'} />)

    expect(screen.getByRole('heading', { level: 3, name: '订单总数汇总' })).toBeInTheDocument()
    expect(container.querySelector('strong')?.textContent).toBe('5 笔')
    expect(container.textContent).not.toContain('###')
    expect(container.textContent).not.toContain('**')
  })

  it('renders GFM tables emitted for 商品/单据 lists', () => {
    const content = [
      '| 商品名称 | 商品编码 | 规格数量 |',
      '|---|---|---|',
      '| 航空笼 | 0001 | 1个 |',
      '| 清洁棒 | ls001 | 1根 |',
    ].join('\n')
    const { container } = render(<Markdown content={content} />)

    expect(screen.getByRole('table')).toBeInTheDocument()
    expect(screen.getByText('商品名称')).toBeInTheDocument()
    expect(screen.getAllByRole('row')).toHaveLength(3)
    expect(container.textContent).not.toContain('|---|')
  })

  it('renders inline code and links safely', () => {
    const { container } = render(<Markdown content={'权限 `system:role:add` 见 [文档](https://example.com)'} />)

    expect(container.querySelector('code')?.textContent).toBe('system:role:add')
    const link = screen.getByRole('link', { name: '文档' })
    expect(link).toHaveAttribute('href', 'https://example.com')
    expect(link).toHaveAttribute('rel', 'noreferrer')
  })
})
