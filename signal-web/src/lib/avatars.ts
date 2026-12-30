const masterAvatars = new Map<string, string>([
  ['워런버핏', '/avatars/buffett.jpg'],
  ['워렌버핏', '/avatars/buffett.jpg'],
  ['찰리멍거', '/avatars/munger.jpg'],
  ['벤저민그레이엄', '/avatars/graham.jpg'],
  ['벤자민그레이엄', '/avatars/graham.jpg'],
  ['벤저민그레이햄', '/avatars/graham.jpg'],
  ['제시리버모어', '/avatars/livermore.jpg'],
  ['마틴럭', '/avatars/luck.jpg'],
  ['고베르단가잘라', '/avatars/gazala.jpg'],
  ['제이로', '/avatars/low.jpg'],
  ['마크미너비니', '/avatars/minervini.jpg'],
  ['마크미네르비니', '/avatars/minervini.jpg'],
  ['니콜라스다바스', '/avatars/darvas.jpg'],
  ['니콜라스다비스', '/avatars/darvas.jpg'],
  ['니콜라스다버스', '/avatars/darvas.jpg'],
  ['윌리엄오닐', '/avatars/oneil.jpg'],
  ['윌리엄오네일', '/avatars/oneil.jpg'],
  ['스탠리드러켄밀러', '/avatars/druckenmiller.jpg'],
  ['스탠리드러큰밀러', '/avatars/druckenmiller.jpg'],
  ['피터린치', '/avatars/lynch.jpg'],
  ['폴튜더존스', '/avatars/jones.jpg'],
  ['린다라쉬케', '/avatars/raschke.jpg'],
]);

const avatars = new Map<string, string>([
  ...masterAvatars,
  ['퀀트기술적분석', '/avatars/quant.svg'],
  ['퀀트', '/avatars/quant.svg'],
  ['기술적분석', '/avatars/quant.svg'],
  ['수급시장흐름', '/avatars/flow.svg'],
  ['수급', '/avatars/flow.svg'],
  ['섹터매크로', '/avatars/macro.svg'],
  ['매크로', '/avatars/macro.svg'],
  ['펀더멘털재무', '/avatars/fundamental.svg'],
  ['펀더멘탈재무', '/avatars/fundamental.svg'],
  ['리스크반대의견', '/avatars/risk.svg'],
  ['리스크', '/avatars/risk.svg'],
  ['뉴스이벤트', '/avatars/events.svg'],
  ['시장분석가', '/avatars/market.svg'],
  ['뉴스분석가', '/avatars/news.svg'],
  ['여론분석가', '/avatars/sentiment.svg'],
  ['재무분석가', '/avatars/finance.svg'],
  ['상승론자', '/avatars/bull.svg'],
  ['하락론자', '/avatars/bear.svg'],
  ['리서치매니저', '/avatars/research.svg'],
  ['공격형', '/avatars/attack.svg'],
  ['중립형', '/avatars/neutral.svg'],
  ['보수형', '/avatars/safe.svg'],
  ['트레이더', '/avatars/trader.svg'],
  ['비중점검', '/avatars/weight.svg'],
  ['내계좌비중점검', '/avatars/weight.svg'],
  ['의장', '/avatars/chair.svg'],
]);

export function speakerKey(name: string) {
  return name.normalize('NFC').replace(/[\s·ㆍ•/.,&()'’_-]/g, '');
}

export function isMasterSpeaker(name: string) {
  return masterAvatars.has(speakerKey(name));
}

export function speakerAvatar(name: string) {
  return avatars.get(speakerKey(name));
}

const expertPerspectives = new Set([
  '시장 분석가', '뉴스 분석가', '여론 분석가', '리서치 매니저', '중립형', '트레이더',
].map(speakerKey));

export function isExpertPerspective(name: string) {
  return expertPerspectives.has(speakerKey(name));
}
