// A successful refresh owns the submitted snapshot. Edits made afterwards stay
// in the raw draft and must never be replaced by that job's older recipe.
const editable = ['area', 'title', 'subtitle', 'language', 'page', 'style', 'views', 'places'];
export function reconcileRefreshDraft(submitted, current, canonical, expectedRevision) {
  if (!submitted || canonical.revision !== expectedRevision) {
    return { conflict: true, spec: structuredClone(current), hasLaterEdits: true };
  }
  const spec = structuredClone(canonical.spec);
  let hasLaterEdits = false;
  for (const key of editable) {
    if (JSON.stringify(submitted[key]) !== JSON.stringify(current[key])) {
      hasLaterEdits = true;
      if (key in current) spec[key] = structuredClone(current[key]);
      else delete spec[key];
    }
  }
  return { conflict: false, spec, hasLaterEdits };
}
