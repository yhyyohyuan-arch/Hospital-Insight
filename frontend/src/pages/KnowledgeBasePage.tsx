import React, { useEffect, useState } from 'react';
import { Card, Input, Segmented, Space, Spin, Tag, Typography } from 'antd';
import { api } from '../services/api';

const { Title, Text, Paragraph } = Typography;

export const KnowledgeBasePage: React.FC = () => {
  const [loading, setLoading] = useState(true);
  const [category, setCategory] = useState<string>('all');
  const [keyword, setKeyword] = useState('');
  const [items, setItems] = useState<any[]>([]);

  useEffect(() => {
    setLoading(true);
    api
      .get('/api/v1/knowledge', {
        params: {
          ...(category !== 'all' ? { category } : {}),
          ...(keyword.trim() ? { q: keyword.trim() } : {}),
        },
      })
      .then((res) => setItems(res.data.items || []))
      .finally(() => setLoading(false));
  }, [category, keyword]);

  return (
    <Space direction="vertical" size={16} style={{ width: '100%' }}>
      <Space style={{ justifyContent: 'space-between', width: '100%' }}>
        <div>
          <Title level={4} style={{ margin: 0, color: '#0f2537' }}>
            医院经营知识库
          </Title>
          <Text type="secondary">
            指标口径、DRG 分析方法、成本控制规范与典型案例 · 强制标注来源与版本
          </Text>
        </div>
        <Tag color="blue">DEMO_ONLY</Tag>
      </Space>

      <Space wrap>
        <Segmented
          value={category}
          onChange={(v) => setCategory(String(v))}
          options={[
            { label: '全部', value: 'all' },
            { label: '指标口径', value: 'metric' },
            { label: 'DRG 知识', value: 'drg' },
            { label: '成本管控', value: 'cost' },
            { label: '典型案例', value: 'case' },
          ]}
        />
        <Input.Search
          placeholder="检索标题、口径或案例..."
          allowClear
          style={{ width: 260 }}
          onSearch={setKeyword}
        />
      </Space>

      {loading ? (
        <Spin style={{ display: 'block', margin: '40px auto' }} />
      ) : (
        <Space direction="vertical" size={12} style={{ width: '100%' }}>
          {items.map((a) => (
            <Card
              key={a.article_code}
              variant="borderless"
              title={
                <Space>
                  <Tag color="cyan">{a.category}</Tag>
                  <span>{a.title}</span>
                </Space>
              }
              extra={<Tag>{a.version}</Tag>}
            >
              <Paragraph strong style={{ marginBottom: 6 }}>{a.summary}</Paragraph>
              <Paragraph style={{ marginBottom: 8 }}>{a.content}</Paragraph>
              <Text type="secondary" style={{ fontSize: 12 }}>
                来源：{a.source_ref} | 适用范围：{a.applicable_scope}
              </Text>
            </Card>
          ))}
        </Space>
      )}
    </Space>
  );
};

export default KnowledgeBasePage;
