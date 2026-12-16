import { describe, expect, it } from "vitest";
import { isAnalysisGraph } from "./analysisGraph";

const node = (id: string, layer?: string) => ({
  id,
  type: "service",
  position: { x: 0, y: 0 },
  data: { title: id, type: "Source file", language: "Python", path: `${id}.py`, lines: "1", snippet: "x = 1", tone: "green", confidence: "c", graph_layer: layer },
});

const base = () => ({
  source: { kind: "github", label: "demo/sample", revision: null },
  snapshot_id: "abc",
  nodes: [node("file:a")],
  edges: [],
  files_analyzed: 1,
  files_with_parser_gaps: 0,
  unsupported_files_excluded: 0,
  language_counts: { Python: 1 },
  coverage: "static",
  execution_observed: false,
});

describe("isAnalysisGraph", () => {
  it("accepts a response from an older API without flow or variable fields", () => {
    expect(isAnalysisGraph(base())).toBe(true);
  });

  it("accepts a valid variable layer", () => {
    const graph = {
      ...base(),
      variable_nodes: [node("var:a", "variable"), node("var:b", "variable")],
      variable_edges: [{ id: "e", source: "var:a", target: "var:b", label: "derives from" }],
      variable_coverage: "covered",
      variable_evidence_truncated: false,
    };
    expect(isAnalysisGraph(graph)).toBe(true);
  });

  it("rejects variable edges that reference unknown variable nodes", () => {
    const graph = {
      ...base(),
      variable_nodes: [node("var:a", "variable")],
      variable_edges: [{ id: "e", source: "var:a", target: "var:missing" }],
    };
    expect(isAnalysisGraph(graph)).toBe(false);
  });

  it("rejects variable edges that point at file nodes", () => {
    const graph = {
      ...base(),
      variable_nodes: [node("var:a", "variable")],
      variable_edges: [{ id: "e", source: "var:a", target: "file:a" }],
    };
    expect(isAnalysisGraph(graph)).toBe(false);
  });

  it("rejects malformed variable fields and empty or non-object input", () => {
    expect(isAnalysisGraph({ ...base(), variable_nodes: "nope" })).toBe(false);
    expect(isAnalysisGraph({ ...base(), variable_coverage: 3 })).toBe(false);
    expect(isAnalysisGraph({ ...base(), variable_nodes: [{ id: 1 }] })).toBe(false);
    expect(isAnalysisGraph({ ...base(), nodes: [] })).toBe(false);
    expect(isAnalysisGraph(null)).toBe(false);
  });
});

describe("response fields added for exclusions", () => {
  it("does not reject responses that include intake_exclusions", () => {
    expect(isAnalysisGraph({ ...base(), intake_exclusions: { not_utf8: 1 }, analysis_time_limited: false })).toBe(true);
  });
});
