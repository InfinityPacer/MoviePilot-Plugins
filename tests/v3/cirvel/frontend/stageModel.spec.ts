import { describe, expect, it } from 'vitest'

import { buildStageHeadline, buildStageSubline } from '@/data/stageModel'

const GIB = 1024 ** 3

describe('stageModel', () => {
  it('omits 近 7 天 from subline when connected with no weekly activity in both empty and cumulative-only states', () => {
    const idleStats = { weekAddedTitles: 0, weekFreedBytes: 0, totalFreedBytes: 0 }
    expect(buildStageHeadline({ connected: true, stats: idleStats }).lines).toEqual([
      { prefix: '媒体库一切就绪' },
      { prefix: '入库与删片会自动同步' },
    ])
    expect(buildStageSubline({ connected: true, stats: idleStats, serverName: 'LabPlex' })).toBe('')
    expect(buildStageSubline({ connected: true, stats: idleStats, compact: true, serverName: 'LabPlex' })).toBe(
      'LabPlex',
    )
    expect(buildStageSubline({ connected: true, stats: idleStats, compact: true, serverName: 'Plex' })).toBe('')
    expect(buildStageSubline({ connected: true, stats: idleStats, compact: true, serverName: '   ' })).toBe('')
    expect(buildStageSubline({ connected: true, stats: idleStats, compact: true })).toBe('')

    const totalOnlyStats = { weekAddedTitles: 0, weekFreedBytes: 0, totalFreedBytes: 50 * GIB }
    expect(buildStageHeadline({ connected: true, stats: totalOnlyStats }).lines).toEqual([
      { prefix: '媒体库一切就绪' },
      { prefix: '累计腾出 ', accent: '50 GB' },
    ])
    expect(buildStageSubline({ connected: true, stats: totalOnlyStats, serverName: 'LabPlex' })).toBe('')
    expect(buildStageSubline({ connected: true, stats: totalOnlyStats, compact: true, serverName: 'LabPlex' })).toBe(
      'LabPlex',
    )
    expect(buildStageSubline({ connected: true, stats: totalOnlyStats, compact: true })).toBe('')
  })

  it('prefixes 近 7 天 when weekly stats exist and appends 累计已腾出 only when total exceeds weekly freed bytes', () => {
    // 1. 本周新增且本周腾出，累计大于本周：副行补充累计值
    expect(
      buildStageSubline({
        connected: true,
        stats: { weekAddedTitles: 3, weekFreedBytes: 10 * GIB, totalFreedBytes: 50 * GIB },
        serverName: 'LabPlex',
      }),
    ).toBe('近 7 天 · 累计已腾出 50 GB')

    // 2. 本周新增且本周腾出，累计等于本周：避免与大标题重复展示同一数字
    expect(
      buildStageSubline({
        connected: true,
        stats: { weekAddedTitles: 3, weekFreedBytes: 10 * GIB, totalFreedBytes: 10 * GIB },
        serverName: 'LabPlex',
      }),
    ).toBe('近 7 天')
    expect(
      buildStageSubline({
        connected: true,
        stats: { weekAddedTitles: 3, weekFreedBytes: 10 * GIB, totalFreedBytes: 10 * GIB },
        compact: true,
        serverName: 'LabPlex',
      }),
    ).toBe('近 7 天 · LabPlex')

    // 3. 仅本周新增，历史有累计腾出：大标题未显示释放容量，副行展示累计值
    expect(
      buildStageSubline({
        connected: true,
        stats: { weekAddedTitles: 2, weekFreedBytes: 0, totalFreedBytes: 24 * GIB },
      }),
    ).toBe('近 7 天 · 累计已腾出 24 GB')
    expect(
      buildStageSubline({
        connected: true,
        stats: { weekAddedTitles: 2, weekFreedBytes: 0, totalFreedBytes: 0 },
        compact: true,
        serverName: 'LabPlex',
      }),
    ).toBe('近 7 天 · LabPlex')

    // 4. 仅本周腾出：累计大于本周时补充累计值，相等时不重复
    expect(
      buildStageSubline({
        connected: true,
        stats: { weekAddedTitles: 0, weekFreedBytes: 16 * GIB, totalFreedBytes: 40 * GIB },
      }),
    ).toBe('近 7 天 · 累计已腾出 40 GB')
    expect(
      buildStageSubline({
        connected: true,
        stats: { weekAddedTitles: 0, weekFreedBytes: 16 * GIB, totalFreedBytes: 16 * GIB },
      }),
    ).toBe('近 7 天')
  })

  it('keeps error and disconnected sublines unchanged', () => {
    const emptyStats = { weekAddedTitles: 0, weekFreedBytes: 0, totalFreedBytes: 0 }
    expect(buildStageSubline({ connected: false, stats: emptyStats })).toBe(
      '完成下面三步，Plex 里的入库与删片就会自动同步到这里。',
    )
    expect(buildStageSubline({ connected: false, stats: emptyStats, compact: true })).toBe(
      '复制插件密钥并在 Cirvel 完成连接',
    )
    expect(buildStageSubline({ connected: true, error: true, errorMessage: '连接超时', stats: emptyStats })).toBe(
      '连接超时。',
    )
    expect(buildStageSubline({ connected: true, error: true, stats: emptyStats, compact: true })).toBe('刷新后再试一次')
  })
})
