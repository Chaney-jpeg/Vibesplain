import type { Edge, Node } from "@xyflow/react";

export type DemoNodeData = {
  title: string;
  type: string;
  language: string;
  path: string;
  lines: string;
  snippet: string;
  tone: string;
  confidence: string;
  parse_status?: string;
  source_start_line?: number;
  source_end_line?: number;
  graph_layer?: "file" | "flow" | "variable";
  variable_scope?: string;
  variable_kind?: "variable" | "parameter";
  flow_kind?: "symbol" | "route" | "source";
  route_method?: string;
  route_path?: string;
  handler_name?: string;
  flow_evidence?: Array<{
    id: string;
    kind: "route" | "symbol";
    title: string;
    start_line: number;
    end_line: number;
    authority: string;
    excerpt: string;
  }>;
  symbols?: Array<{ kind: string; name: string; start_line: number; end_line: number; excerpt?: string }>;
  limitations?: string[];
  headings?: string[];
};
export type DemoNode = Node<DemoNodeData, "service">;
export type EvidenceEdge = Edge<{
  authority?: string;
  source_path?: string;
  start_line?: number | null;
  excerpt?: string;
  relation?: string;
}>;


export type AnalysisGraph = {
  source: { kind: string; label: string; revision: string | null };
  snapshot_id: string | null;
  nodes: DemoNode[];
  edges: EvidenceEdge[];
  files_analyzed: number;
  files_with_parser_gaps: number;
  unsupported_files_excluded: number;
  language_counts: Record<string, number>;
  coverage: string;
  flow_nodes?: DemoNode[];
  flow_edges?: EvidenceEdge[];
  flow_coverage?: string;
  flow_evidence_truncated?: boolean;
  variable_nodes?: DemoNode[];
  variable_edges?: EvidenceEdge[];
  variable_coverage?: string;
  variable_evidence_truncated?: boolean;
  variable_bindings_total?: number;
  intake_exclusions?: Record<string, number>;
  analysis_time_limited?: boolean;
  execution_observed: boolean;
};

export function isAnalysisGraph(value: unknown): value is AnalysisGraph {
  if (!value || typeof value !== "object") return false;
  const graph = value as Partial<AnalysisGraph>;
  if (
    !graph.source ||
    typeof graph.source.kind !== "string" ||
    typeof graph.source.label !== "string" ||
    (graph.source.revision !== null && typeof graph.source.revision !== "string") ||
    (graph.snapshot_id !== null && typeof graph.snapshot_id !== "string") ||
    !Array.isArray(graph.nodes) ||
    graph.nodes.length === 0 ||
    !Array.isArray(graph.edges) ||
    typeof graph.files_analyzed !== "number" ||
    typeof graph.files_with_parser_gaps !== "number" ||
    typeof graph.unsupported_files_excluded !== "number" ||
    !graph.language_counts ||
    typeof graph.language_counts !== "object" ||
    Array.isArray(graph.language_counts) ||
    typeof graph.coverage !== "string" ||
    typeof graph.execution_observed !== "boolean" ||
    (graph.flow_nodes !== undefined && !Array.isArray(graph.flow_nodes)) ||
    (graph.flow_edges !== undefined && !Array.isArray(graph.flow_edges)) ||
    (graph.flow_coverage !== undefined && typeof graph.flow_coverage !== "string") ||
    (graph.flow_evidence_truncated !== undefined && typeof graph.flow_evidence_truncated !== "boolean") ||
    (graph.variable_nodes !== undefined && !Array.isArray(graph.variable_nodes)) ||
    (graph.variable_edges !== undefined && !Array.isArray(graph.variable_edges)) ||
    (graph.variable_coverage !== undefined && typeof graph.variable_coverage !== "string") ||
    (graph.variable_evidence_truncated !== undefined && typeof graph.variable_evidence_truncated !== "boolean")
  ) return false;

  const nodeIds = new Set<string>();
  for (const node of graph.nodes) {
    if (
      !node ||
      typeof node !== "object" ||
      typeof node.id !== "string" ||
      typeof node.data?.title !== "string" ||
      typeof node.data?.path !== "string" ||
      typeof node.data?.snippet !== "string"
    ) return false;
    nodeIds.add(node.id);
  }
  const validFileEdges = graph.edges.every((edge) =>
    Boolean(
      edge &&
      typeof edge.id === "string" &&
      typeof edge.source === "string" &&
      nodeIds.has(edge.source) &&
      typeof edge.target === "string" &&
      nodeIds.has(edge.target),
    ),
  );
  const parsedFlowNodes = graph.flow_nodes ?? [];
  const validFlowNodes = parsedFlowNodes.every((node) =>
    Boolean(
      node &&
      typeof node.id === "string" &&
      typeof node.data?.title === "string" &&
      typeof node.data?.path === "string" &&
      typeof node.data?.snippet === "string",
    ),
  );
  if (!validFlowNodes) return false;
  const flowNodeIds = new Set(parsedFlowNodes.map((node) => node.id));
  const validFlowEdges = (graph.flow_edges ?? []).every((edge) =>
    Boolean(
      edge &&
      typeof edge.id === "string" &&
      typeof edge.source === "string" &&
      flowNodeIds.has(edge.source) &&
      typeof edge.target === "string" &&
      flowNodeIds.has(edge.target),
    ),
  );
  const variableNodes = graph.variable_nodes ?? [];
  const variableNodeIds = new Set<string>();
  for (const node of variableNodes) {
    if (!node || typeof node.id !== "string" || typeof node.data?.title !== "string" || typeof node.data?.path !== "string" || typeof node.data?.snippet !== "string") return false;
    variableNodeIds.add(node.id);
  }
  const validVariableEdges = (graph.variable_edges ?? []).every((edge) =>
    Boolean(edge && typeof edge.id === "string" && variableNodeIds.has(edge.source) && variableNodeIds.has(edge.target)),
  );
  return validFileEdges && validFlowNodes && validFlowEdges && validVariableEdges;
}

