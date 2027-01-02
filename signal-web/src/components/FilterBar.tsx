'use client';

import { PassedOnlyButton } from './LlmVerdict';
import { ASSET_GROUPS, type AssetGroup } from '@/lib/asset-filter';
import { SORT_OPTIONS, SOURCE_LABELS, SOURCES, type SortKey, type Source } from '@/lib/home-grid';

export type SourceFilter = 'ALL' | Source;

function Select<T extends string>({ label, value, options, onChange }: {
  label: string;
  value: T;
  options: { value: T; label: string; disabled?: boolean }[];
  onChange: (value: T) => void;
}) {
  return (
    <select aria-label={label} value={value} onChange={event => onChange(event.target.value as T)}>
      {options.map(o => <option key={o.value} value={o.value} disabled={o.disabled}>{o.label}</option>)}
    </select>
  );
}

interface Props {
  source: SourceFilter;
  assetGroup: AssetGroup;
  sortBy: SortKey;
  // 데이터가 없는 선택지는 목록에 남기되 고를 수 없게 한다.
  availableSources: ReadonlySet<Source>;
  availableAssets: ReadonlySet<AssetGroup | null>;
  availableSorts: ReadonlySet<SortKey>;
  onSource: (value: SourceFilter) => void;
  onAssetGroup: (value: AssetGroup) => void;
  onSort: (value: SortKey) => void;
  notice?: string;
  passedOnly: boolean;
  passedAvailable: boolean;
  onPassedOnly: (value: boolean) => void;
}

export default function FilterBar({
  source, assetGroup, sortBy, availableSources, availableAssets, availableSorts, onSource, onAssetGroup, onSort,
  notice, passedOnly, passedAvailable, onPassedOnly,
}: Props) {
  return (
    <div className="catalog-filters">
      {notice && <p className="catalog-notice">{notice}</p>}
      <div className="filters" role="group" aria-label="목록 필터">
        <Select<SourceFilter> label="출처" value={source} onChange={onSource} options={[
          { value: 'ALL', label: '전체 출처' },
          ...SOURCES.map(s => ({ value: s, label: SOURCE_LABELS[s], disabled: !availableSources.has(s) })),
        ]} />
        <Select label="자산" value={assetGroup} onChange={onAssetGroup} options={ASSET_GROUPS.map(g =>
          g === 'ALL' ? { value: g, label: '모든 자산' } : { value: g, label: g, disabled: !availableAssets.has(g) }
        )} />
        <Select label="정렬" value={sortBy} onChange={onSort} options={SORT_OPTIONS.map(o =>
          ({ ...o, disabled: !availableSorts.has(o.value) })
        )} />
        <PassedOnlyButton active={passedOnly} available={passedAvailable} onChange={onPassedOnly} />
      </div>
    </div>
  );
}
