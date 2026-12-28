// 원본 engine.ts 로 대조용 기대값을 만든다. 원본은 읽기만 한다.
//
// 실행 (저장소 루트):
//   bun tests/judge_parity/gen_expected.ts <원본 engine.ts 경로>
//   JUDGE_ENGINE_TS=<경로> bun tests/judge_parity/gen_expected.ts
//
// 입력: tests/fixtures/judge/inputs.json (make_inputs.py 산출물)
// 출력: tests/fixtures/judge/expected.json     시점별 compute / buildJudges / aggregateVotes / screenStock
//       tests/fixtures/judge/definitions.json  알고리즘 정의와 판정단 조건표(라벨·가중치)
import { readFileSync, writeFileSync } from "node:fs";
import { resolve } from "node:path";

type Row = [string, number, number, number, number, number];
type JudgeCond = { label: string; weight: number; value: boolean | null; detail?: string };

const enginePath = process.argv[2] ?? process.env.JUDGE_ENGINE_TS;
if (!enginePath) {
  console.error("원본 engine.ts 경로를 인자 또는 JUDGE_ENGINE_TS 로 지정하세요.");
  process.exit(1);
}

// 원본이 내보내지 않는 두 가지를 메모리 사본에서만 노출한다. 계산식은 건드리지 않는다.
//   1) compute() 지역 변수인 볼린저 상·하단
//   2) judgeFrom() 이 받은 조건표 — 근거 문장에는 상위 몇 개만 나오므로 전부 대조하려면 필요
function expose(source: string, anchor: string, replacement: string): string {
  if (source.split(anchor).length !== 2) throw new Error(`원본 구조가 바뀌었습니다: ${anchor}`);
  return source.replace(anchor, () => replacement);
}
let source = readFileSync(resolve(enginePath), "utf-8");
source = expose(source, "    bars, closes, ma, rsi, macd,", "    bbUpper, bbLower, bars, closes, ma, rsi, macd,");
source = expose(source, "  const known = conds.filter((c) => c.value !== null);",
  "  (globalThis as any).__judgeConds.push(conds);\n  const known = conds.filter((c) => c.value !== null);");
const js = new Bun.Transpiler({ loader: "ts" }).transformSync(source);
const engine = await import(`data:text/javascript;base64,${Buffer.from(js).toString("base64")}`);

const judgeConds: JudgeCond[][] = [];
(globalThis as any).__judgeConds = judgeConds;

const dir = resolve(import.meta.dir, "../fixtures/judge");
const inputs = JSON.parse(readFileSync(`${dir}/inputs.json`, "utf-8"));
const toBars = (rows: Row[]) => rows.map(([date, o, h, l, c, v]) => ({ date, o, h, l, c, v }));

const SERIES = [
  "rsi", "macd", "macdSignal", "macdHist", "pctB", "bandWidth", "bbUpper", "bbLower", "stochK", "stochD",
  "adx", "plusDI", "minusDI", "mfi", "obv", "atr",
] as const;

// screenStock 선택 조합: 선택 없음 / 조건식만 / 개별 조건만 / 혼합 / 수급 필터 안내 / 모르는 ID
const SELECTIONS: [string[], string[]][] = [
  [[], []],
  [["P01", "P03", "P12", "P18", "P20"], []],
  [[], ["K05", "K30"]],
  [["P04", "P13", "P22"], ["K17", "K50"]],
  [["R1", "R5", "R3", "R4"], ["K35"]],
  [["P02", "P99"], ["K25"]],
];

const tri = (v: boolean | null) => (v === null ? "-" : v ? "T" : "F");
let judgeSheet: string | null = null;
let judgeTable: unknown = null;

const expected: Record<string, Record<string, unknown>> = {};
for (const [name, input] of Object.entries<any>(inputs)) {
  const bars = toBars(input.bars);
  const extra = {
    ...input.extra,
    indexBars: input.extra.indexBars === null ? null : toBars(input.extra.indexBars),
  };
  expected[name] = {};
  for (const cut of input.cuts as number[]) {
    const r = engine.compute(bars.slice(0, cut), extra);
    judgeConds.length = 0;
    const judges = engine.buildJudges(r, extra);

    // 조건표의 라벨·가중치는 입력과 무관해야 하므로 한 번만 저장한다
    const table = judges.map((j: any, i: number) => ({
      no: j.no, name: j.name, group: j.group, strategy: j.strategy,
      conds: judgeConds[i]!.map((c) => [c.label, c.weight]),
    }));
    const sheet = JSON.stringify(table);
    if (judgeSheet !== null && judgeSheet !== sheet) throw new Error("판정단 조건표가 시점마다 다릅니다.");
    judgeSheet = sheet;
    judgeTable = table;

    expected[name][String(cut)] = {
      conditions: r.conditions,
      screen: r.screen,
      metrics: r.metrics,
      levels: r.levels,
      // 각 지표 시리즈의 마지막 값
      series: Object.fromEntries(SERIES.map((key) => [key, r[key].at(-1) ?? null])),
      ma: Object.fromEntries(Object.keys(r.ma).map((p) => [p, r.ma[p].at(-1) ?? null])),
      signal: r.signal,
      plan: r.plan,
      score: r.score,
      indicators: r.indicators,
      pattern: r.pattern,
      trendSlopePct: r.trendSlopePct,
      exclusions: r.exclusions,
      unknownExclusions: r.unknownExclusions,
      classification: r.classification,
      judges: judges.map(({ name: _n, group: _g, strategy: _s, ...rest }: any) => rest),
      judgeValues: judgeConds.map((conds) => conds.map((c) => tri(c.value)).join("")),
      judgeDetails: judgeConds.map((conds) => conds.map((c) => c.detail ?? null)),
      votes: engine.aggregateVotes(judges),
      screenStock: SELECTIONS.map(([s, c]) => engine.screenStock(r, s, c)),
    };
  }
}

// 시점마다 한 줄로 써서 파일 크기를 줄이고 재생성 diff 를 시점 단위로 만든다
const body = Object.entries(expected).map(([name, cuts]) =>
  `${JSON.stringify(name)}: {\n${Object.entries(cuts).map(([cut, v]) => `"${cut}": ${JSON.stringify(v)}`).join(",\n")}\n}`);
writeFileSync(`${dir}/expected.json`, `{\n${body.join(",\n")}\n}\n`);
writeFileSync(`${dir}/definitions.json`, JSON.stringify({
  coreCombos: engine.CORE_COMBOS, strategies: engine.STRATEGIES, conditions50: engine.CONDITIONS50,
  allIds: engine.ALL_SCREEN_DEFS.map((d: any) => d.id),
  judges: judgeTable, selections: SELECTIONS,
}, null, 1) + "\n");
console.log(`${dir}/expected.json, definitions.json 저장`);
