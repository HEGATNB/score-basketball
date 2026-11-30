export function predictionMethod(version?: string) {
  if (version === 'model-v1' || version?.startsWith('model-v1+')) return 'prediction.method.neural';
  if (version === 'statistical-v1' || version === 'statistical-v2') return 'prediction.method.statistical';
  if (version === 'records-only') return 'prediction.method.records';
  return 'prediction.method.unknown';
}
