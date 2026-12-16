import asyncio,json,os
from pathlib import Path
import psycopg
from app.ai import ModelResponse
from app.retrieval.database import initialize_policies
from evals.run_variants import _load_scenarios,_run_single_case,TelemetryModelClientWrapper
from evals.run_eval import run_evaluation
class Recorded:
 mode='live'
 intent='POLICY_INQUIRY'
 def call(self, request):
  assert request.stage=='intent'
  return ModelResponse(json.dumps({'intent':self.intent}),'live',True,'recorded-development')
async def main():
 cases=list(map(json.loads,open('evals/cases.jsonl')))
 definitions=_load_scenarios(Path('evals/scenarios.json'),{c['seedScenario'] for c in cases})
 recorded={r['caseId']:r for r in map(json.loads,open('evals/results/test-v5-f48e0af/c1/test_variant_C.jsonl'))}
 model=Recorded(); wrapper=TelemetryModelClientWrapper(model)
 with psycopg.connect(os.environ['DATABASE_URL']) as conn:
  repo=initialize_policies(conn)
  for variant in ['B','C']:
   predictions=[]
   for case in cases:
    if variant=='C' and case['caseId'] not in recorded:continue
    if variant=='C':model.intent=recorded[case['caseId']]['predictedIntent'] or 'OUT_OF_SCOPE_OR_UNSAFE'
    predictions.append(await _run_single_case(case,variant=variant,repo=repo,model_wrapper=wrapper if variant=='C' else None,timeout_ms=8000,scenario=definitions[case['seedScenario']]))
   cp=Path('.local/'+variant+'-cases.jsonl');pp=Path('.local/'+variant+'-pred.jsonl')
   ids={p['caseId'] for p in predictions}; cp.write_text(''.join(json.dumps(c)+'\n' for c in cases if c['caseId'] in ids));pp.write_text(''.join(json.dumps(p)+'\n' for p in predictions))
   score=run_evaluation(cp,pp)
   Path('.local/'+variant+'-summary.json').write_text(json.dumps(score,indent=2))
   print(variant,score['byVariant'][variant]['overall']['metrics'])
asyncio.run(main())
