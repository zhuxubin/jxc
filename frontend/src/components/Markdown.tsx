import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'

const heading = (size: number) => ({
  margin: '8px 0 4px',
  fontSize: size,
  fontWeight: 600,
  lineHeight: 1.4,
})

/**
 * Renders assistant answers as Markdown (tables via GFM, which the agent emits
 * for 单据/商品列表). Inline styles keep it readable in both the white
 * assistant bubble and the floating panel without extra CSS files.
 */
export default function Markdown({ content }: { content: string }) {
  return (
    <div style={{ lineHeight: 1.6 }}>
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        components={{
          p: ({ children }) => <p style={{ margin: '0 0 8px' }}>{children}</p>,
          h1: ({ children }) => <h1 style={heading(18)}>{children}</h1>,
          h2: ({ children }) => <h2 style={heading(16)}>{children}</h2>,
          h3: ({ children }) => <h3 style={heading(15)}>{children}</h3>,
          h4: ({ children }) => <h4 style={heading(14)}>{children}</h4>,
          ul: ({ children }) => <ul style={{ margin: '4px 0 8px', paddingLeft: 20 }}>{children}</ul>,
          ol: ({ children }) => <ol style={{ margin: '4px 0 8px', paddingLeft: 20 }}>{children}</ol>,
          li: ({ children }) => <li style={{ margin: '2px 0' }}>{children}</li>,
          a: ({ href, children }) => (
            <a href={href} target="_blank" rel="noreferrer">{children}</a>
          ),
          table: ({ children }) => (
            <div style={{ overflowX: 'auto' }}>
              <table style={{ borderCollapse: 'collapse', margin: '8px 0', width: '100%' }}>
                {children}
              </table>
            </div>
          ),
          th: ({ children }) => (
            <th style={{ border: '1px solid #e8e8e8', background: '#fafafa', padding: '4px 8px', textAlign: 'left', fontWeight: 600 }}>
              {children}
            </th>
          ),
          td: ({ children }) => (
            <td style={{ border: '1px solid #e8e8e8', padding: '4px 8px', textAlign: 'left' }}>
              {children}
            </td>
          ),
          pre: ({ children }) => (
            <pre style={{ background: '#fafafa', border: '1px solid #f0f0f0', borderRadius: 4, fontSize: 12, margin: '8px 0', overflowX: 'auto', padding: 8 }}>
              {children}
            </pre>
          ),
          code: ({ className, children }) =>
            className ? (
              <code style={{ fontSize: 12, whiteSpace: 'pre-wrap' }}>{children}</code>
            ) : (
              <code style={{ background: 'rgba(0, 0, 0, 0.06)', borderRadius: 4, fontSize: 12, padding: '1px 4px' }}>
                {children}
              </code>
            ),
          blockquote: ({ children }) => (
            <blockquote style={{ borderLeft: '3px solid #e8e8e8', color: '#8c8c8c', margin: '8px 0', paddingLeft: 10 }}>
              {children}
            </blockquote>
          ),
        }}
      >
        {content}
      </ReactMarkdown>
    </div>
  )
}
