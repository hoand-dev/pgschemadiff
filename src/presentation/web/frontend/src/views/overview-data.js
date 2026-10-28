export function filterValues(changes, field) {
  return [...new Set(changes.map((change) => change[field]).filter(Boolean))];
}

export function riskFilterValues() {
  return ['safe', 'warning', 'dangerous', 'destructive', 'blocked'];
}

export function filterChanges(changes, opFilter, riskFilter) {
  return changes.filter((change) =>
    (opFilter === 'all' || change.op === opFilter)
    && (riskFilter === 'all' || change.risk === riskFilter));
}
