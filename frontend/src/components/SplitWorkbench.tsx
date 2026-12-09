import React, { useEffect, useState } from 'react';
import { Button, Drawer } from 'antd';
import { MenuFoldOutlined, MenuUnfoldOutlined } from '@ant-design/icons';

export interface SplitWorkbenchProps {
  /** Top filter/action bar (fixed, does not scroll with main area) */
  toolbar?: React.ReactNode;
  /** Left primary content area (independent overflow-y: auto) */
  main: React.ReactNode;
  /** Right auxiliary/evidence/action panel (independent overflow-y: auto) */
  aside: React.ReactNode;
  /** Desktop aside width (320-440px), default 380px */
  asideWidth?: number;
  /** Allow collapsing the aside panel, default true */
  collapsible?: boolean;
  /** Narrow viewport breakpoint for Drawer fallback, default 1024px */
  collapseBreakpoint?: number;
  /** Drawer title on narrow viewports */
  asideTitle?: string;
}

/**
 * HI 3.1 Stage 2 SplitWorkbench prototype:
 * Locks viewport height so left main content and right aside panel scroll independently
 * without dragging each other, and degrades to a Drawer below 1024px.
 */
export const SplitWorkbench: React.FC<SplitWorkbenchProps> = ({
  toolbar,
  main,
  aside,
  asideWidth = 380,
  collapsible = true,
  collapseBreakpoint = 1024,
  asideTitle = '证据与操作栏',
}) => {
  const [isNarrow, setIsNarrow] = useState<boolean>(
    typeof window !== 'undefined' ? window.innerWidth < collapseBreakpoint : false,
  );
  const [asideCollapsed, setAsideCollapsed] = useState(false);
  const [drawerOpen, setDrawerOpen] = useState(false);

  useEffect(() => {
    const onResize = () => setIsNarrow(window.innerWidth < collapseBreakpoint);
    window.addEventListener('resize', onResize);
    return () => window.removeEventListener('resize', onResize);
  }, [collapseBreakpoint]);

  const clampedWidth = Math.min(440, Math.max(320, asideWidth));

  return (
    <div
      data-testid="split-workbench"
      style={{
        display: 'flex',
        flexDirection: 'column',
        flex: 1,
        height: '100%',
        minHeight: 0,
        overflow: 'hidden',
        background: '#f3f7fa',
      }}
    >
      {toolbar && (
        <div
          style={{
            flexShrink: 0,
            padding: '12px 20px',
            background: '#ffffff',
            borderBottom: '1px solid #e6eff4',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            gap: 12,
            flexWrap: 'wrap',
          }}
        >
          <div style={{ flex: 1, minWidth: 0 }}>{toolbar}</div>
          {collapsible && (
            <Button
              size="small"
              icon={isNarrow ? <MenuFoldOutlined /> : asideCollapsed ? <MenuFoldOutlined /> : <MenuUnfoldOutlined />}
              onClick={() => (isNarrow ? setDrawerOpen(true) : setAsideCollapsed((v) => !v))}
            >
              {isNarrow ? asideTitle : asideCollapsed ? '展开右侧栏' : '收起右侧栏'}
            </Button>
          )}
        </div>
      )}

      <div style={{ display: 'flex', flex: 1, minHeight: 0, overflow: 'hidden' }}>
        <div
          data-testid="split-workbench-main"
          style={{
            flex: 1,
            minWidth: 0,
            minHeight: 0,
            overflowY: 'auto',
            padding: '16px 20px',
          }}
        >
          {main}
        </div>

        {!isNarrow && !asideCollapsed && (
          <aside
            data-testid="split-workbench-aside"
            style={{
              width: clampedWidth,
              flexShrink: 0,
              minHeight: 0,
              overflowY: 'auto',
              borderLeft: '1px solid #e6eff4',
              background: '#ffffff',
              padding: '16px',
            }}
          >
            {aside}
          </aside>
        )}
      </div>

      {isNarrow && (
        <Drawer
          title={asideTitle}
          placement="right"
          open={drawerOpen}
          onClose={() => setDrawerOpen(false)}
          width="min(92vw, 400px)"
        >
          {aside}
        </Drawer>
      )}
    </div>
  );
};
