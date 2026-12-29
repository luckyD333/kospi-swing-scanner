import type { CardProps } from '@/lib/adapt';

export type AssetGroup = 'ALL' | '주식' | 'ETF';

export const DEFAULT_ASSET_GROUP: AssetGroup = 'ALL';

export const ASSET_GROUPS: AssetGroup[] = [DEFAULT_ASSET_GROUP, '주식', 'ETF'];

type Classified = Pick<CardProps, 'pool' | 'productType'>;

export const isEtfCard = (card: Classified): boolean =>
  card.pool === 'ETN_ETF' || card.productType === 'ETF' || card.productType === 'ETN';

// 출처에서 주식으로 검증한 종목은 STOCK으로 전달한다.
export function assetGroupOf(card: Classified): Exclude<AssetGroup, 'ALL'> | null {
  if (isEtfCard(card)) return 'ETF';
  if (card.productType === 'UNKNOWN') return null;
  return card.productType || card.pool === 'STOCK' ? '주식' : null;
}

export function filterCardsByAssetGroup<T extends Classified>(cards: T[], assetGroup: AssetGroup): T[] {
  return assetGroup === 'ALL' ? cards : cards.filter(card => assetGroupOf(card) === assetGroup);
}
