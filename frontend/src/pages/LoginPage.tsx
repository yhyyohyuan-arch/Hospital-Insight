import React, { useState } from 'react';
import { LockOutlined, MedicineBoxOutlined, SafetyCertificateOutlined, UserOutlined } from '@ant-design/icons';
import { Alert, Badge, Button, Card, Form, Input, Space, Tag, Typography, message } from 'antd';
import { useNavigate } from 'react-router-dom';
import { useAuth } from '../context/AuthContext';

const { Title, Text } = Typography;

export const LoginPage: React.FC = () => {
  const [submitting, setSubmitting] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const { login, health, healthError } = useAuth();
  const navigate = useNavigate();

  const onFinish = async (values: { username: string; password: string }) => {
    setSubmitting(true);
    setErrorMsg(null);
    try {
      await login(values.username, values.password);
      message.success('登录成功');
      navigate('/');
    } catch (err: any) {
      setErrorMsg(err.response?.data?.detail || '登录失败，请检查用户名与密码');
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div
      style={{
        minHeight: '100vh',
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center',
        background: 'linear-gradient(135deg, #0b2e33 0%, #0d7377 52%, #14919b 100%)',
        padding: 16,
      }}
    >
      <Card
        style={{
          width: '100%',
          maxWidth: 420,
          borderRadius: 12,
          boxShadow: '0 16px 40px rgba(0,0,0,0.22)',
        }}
      >
        <div style={{ textAlign: 'center', marginBottom: 24 }}>
          <MedicineBoxOutlined style={{ fontSize: 40, color: '#0d7377' }} />
          <Title level={3} style={{ marginTop: 10, marginBottom: 4, color: '#0b2e33' }}>
            Hospital Insight
          </Title>
          <Text type="secondary">医院经营分析与 DRG 精细化运营管理平台</Text>
          <div style={{ marginTop: 10 }}>
            <Tag color={healthError ? 'error' : 'cyan'}>
              <Badge status={healthError ? 'error' : 'success'} />{' '}
              {healthError
                ? '后端 API 未连接'
                : `服务在线 v${health?.version || '0.1.0'} · ${health?.database_dialect || 'sqlite'}`}
            </Tag>
          </div>
        </div>

        {errorMsg && <Alert type="error" message={errorMsg} showIcon style={{ marginBottom: 16 }} />}

        <Form layout="vertical" onFinish={onFinish} autoComplete="off">
          <Form.Item
            label="账号"
            name="username"
            rules={[{ required: true, message: '请输入账号' }]}
          >
            <Input prefix={<UserOutlined />} placeholder="请输入医院管理平台账号" size="large" />
          </Form.Item>

          <Form.Item
            label="密码"
            name="password"
            rules={[{ required: true, message: '请输入密码' }]}
          >
            <Input.Password prefix={<LockOutlined />} placeholder="请输入登录密码" size="large" />
          </Form.Item>

          <Button
            type="primary"
            htmlType="submit"
            size="large"
            block
            loading={submitting}
            style={{ background: '#0d7377', borderColor: '#0d7377', marginTop: 6 }}
          >
            安全登录
          </Button>
        </Form>

        <div style={{ marginTop: 20, paddingTop: 14, borderTop: '1px solid #f0f0f0' }}>
          <Space align="start" size={8}>
            <SafetyCertificateOutlined style={{ color: '#0d7377', marginTop: 3 }} />
            <Text type="secondary" style={{ fontSize: 12 }}>
              本系统采用 RBAC 角色权限与科室行级数据隔离。所有经营数字由程序确定性计算，严禁编造结论；初始测试账号请参阅项目 README 文档。
            </Text>
          </Space>
        </div>
      </Card>
    </div>
  );
};
