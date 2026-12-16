import { FormEvent, useEffect, useMemo, useRef, useState } from "react";
import {
  Background,
  Controls,
  Handle,
  MarkerType,
  MiniMap,
  Position,
  ReactFlow,
  type Edge,
  type Node,
  type NodeProps,
  type NodeTypes,
  type ReactFlowInstance,
} from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { isAnalysisGraph, type AnalysisGraph, type DemoNode, type DemoNodeData, type EvidenceEdge } from "./analysisGraph";

const API_BASE_URL = import.meta.env.VITE_API_HOST
  ? `https://${import.meta.env.VITE_API_HOST}`
  : "";
const apiUrl = (path: string) => `${API_BASE_URL}${path}`;

const initialNodes: DemoNode[] = [
  { id: "web", type: "service", position: { x: 35, y: 165 }, data: { title: "Checkout UI", type: "Web application", language: "TypeScript", path: "apps/storefront/src/checkout/CheckoutPage.tsx", lines: "18–64", snippet: "async function submitOrder(cart: Cart) {\n  return api.post('/orders', cart);\n}", tone: "pink", confidence: "Illustrative sample" } },
  { id: "gateway", type: "service", position: { x: 270, y: 165 }, data: { title: "API gateway", type: "HTTP service", language: "Python", path: "services/gateway/app/routes/orders.py", lines: "27–51", snippet: "@router.post('/orders')\nasync def create_order(payload: OrderInput):\n    return await orders.create(payload)", tone: "blue", confidence: "Illustrative sample" } },
  { id: "identity", type: "service", position: { x: 485, y: 0 }, data: { title: "Identity service", type: "Authentication", language: "Go", path: "services/identity/internal/auth/session.go", lines: "42–79", snippet: "func ValidateSession(token string) (*Claims, error) {\n    return verifier.Verify(token)\n}", tone: "green", confidence: "Illustrative sample" } },
  { id: "orders", type: "service", position: { x: 500, y: 180 }, data: { title: "Order service", type: "Domain service", language: "Java", path: "services/orders/src/main/java/com/acme/orders/OrderService.java", lines: "31–88", snippet: "public Order placeOrder(Command command) {\n    var order = Order.from(command);\n    repository.save(order);\n    events.publish(new OrderPlaced(order.id()));\n    return order;\n}", tone: "orange", confidence: "Illustrative sample" } },
  { id: "payments", type: "service", position: { x: 760, y: 180 }, data: { title: "Payment service", type: "Payment processing", language: "Kotlin", path: "services/payments/src/main/kotlin/acme/PaymentHandler.kt", lines: "20–73", snippet: "suspend fun authorize(order: Order): PaymentResult {\n    return provider.charge(order.total)\n}", tone: "purple", confidence: "Illustrative sample" } },
  { id: "database", type: "service", position: { x: 1015, y: 160 }, data: { title: "Orders database", type: "Relational store", language: "SQL", path: "db/migrations/014_create_orders.sql", lines: "1–28", snippet: "CREATE TABLE orders (\n  id UUID PRIMARY KEY,\n  customer_id UUID NOT NULL,\n  total_cents BIGINT NOT NULL\n);", tone: "yellow", confidence: "Illustrative sample" } },
  { id: "events", type: "service", position: { x: 760, y: 395 }, data: { title: "Order events", type: "Message stream", language: "Go", path: "services/orders/internal/events/publisher.go", lines: "12–37", snippet: "func Publish(ctx context.Context, event Event) error {\n    return producer.Send(ctx, event.Topic(), event)\n}", tone: "green", confidence: "Illustrative sample" } },
  { id: "notify", type: "service", position: { x: 1015, y: 395 }, data: { title: "Notification worker", type: "Background consumer", language: "Rust", path: "workers/notifications/src/consumer.rs", lines: "55–102", snippet: "pub async fn handle(event: OrderPlaced) -> Result<()> {\n    email.send(receipt_for(event)).await\n}", tone: "red", confidence: "Illustrative sample" } },
  { id: "infra", type: "service", position: { x: 270, y: 420 }, data: { title: "Platform setup", type: "Infrastructure", language: "Terraform / HCL", path: "infra/services/orders/main.tf", lines: "1–48", snippet: "resource \"kubernetes_deployment\" \"orders\" {\n  # service deployment settings\n}", tone: "cyan", confidence: "Illustrative sample" } },
];

const initialEdges: EvidenceEdge[] = [
  { id: "web-gateway", source: "web", target: "gateway", label: "POST /orders", markerEnd: { type: MarkerType.ArrowClosed }, data: { authority: "Illustrative sample" } },
  { id: "gateway-identity", source: "gateway", target: "identity", label: "checks session", markerEnd: { type: MarkerType.ArrowClosed }, data: { authority: "Illustrative sample" } },
  { id: "gateway-orders", source: "gateway", target: "orders", label: "creates order", markerEnd: { type: MarkerType.ArrowClosed }, data: { authority: "Illustrative sample" } },
  { id: "orders-payments", source: "orders", target: "payments", label: "authorizes payment", markerEnd: { type: MarkerType.ArrowClosed }, data: { authority: "Illustrative sample" } },
  { id: "orders-db", source: "orders", target: "database", label: "persists", markerEnd: { type: MarkerType.ArrowClosed }, data: { authority: "Illustrative sample" } },
  { id: "orders-events", source: "orders", target: "events", label: "publishes event", markerEnd: { type: MarkerType.ArrowClosed }, data: { authority: "Illustrative sample" } },
  { id: "events-notify", source: "events", target: "notify", label: "consumed by", markerEnd: { type: MarkerType.ArrowClosed }, data: { authority: "Illustrative sample" } },
  { id: "infra-orders", source: "infra", target: "orders", label: "deploys", markerEnd: { type: MarkerType.ArrowClosed }, data: { authority: "Illustrative sample" } },
];

const nodeTypes: NodeTypes = { service: ServiceNode };
const MAP_FIT_OPTIONS = { padding: 0.14, maxZoom: 1.5 };
const starterQuestions = [
  "What happens after checkout?",
  "How does sign-in reach order creation?",
  "What depends on the orders service?",
];
type LanguageCapabilities = {
  registered_count: number;
  parser_ready_count: number;
  languages: Array<{
    id: string;
    label: string;
    parser_available: boolean;
    resolution: string;
    flows?: { call_extraction: boolean; call_target_resolution: string; route_patterns: string[] };
    variables?: string;
  }>;
};
type FileParseResult = {
  language: string;
  parse_status: string;
  syntax_node_count: number;
  syntax_error_count: number;
  symbols: Array<{ kind: string; name: string; start_line: number; end_line: number }>;
  imports: Array<{ expression: string; start_line: number }>;
  limitations: string[];
};
type AssistantCitation = {
  node_id: string;
  title: string;
  path: string;
  line_start: number | null;
  line_end: number | null;
  snippet: string;
};
type AssistantAnswer = {
  answer: string;
  citations: AssistantCitation[];
  focused_node_ids: string[];
  evidence_found: boolean;
};
type QuestionMode = "ask" | "search";
type InputMode = "github" | "website";

function isAssistantAnswer(value: unknown): value is AssistantAnswer {
  if (!value || typeof value !== "object") return false;
  const answer = value as Partial<AssistantAnswer>;
  return (
    typeof answer.answer === "string" &&
    typeof answer.evidence_found === "boolean" &&
    Array.isArray(answer.citations) &&
    answer.citations.every((citation) =>
      Boolean(
        citation &&
        typeof citation.node_id === "string" &&
        typeof citation.title === "string" &&
        typeof citation.path === "string" &&
        typeof citation.snippet === "string",
      ),
    ) &&
    Array.isArray(answer.focused_node_ids) &&
    answer.focused_node_ids.every((id) => typeof id === "string")
  );
}

function flowCapabilitySummary(capabilities: LanguageCapabilities | null): string {
  if (!capabilities) return "Per-language flow capability details are unavailable.";
  const supported = capabilities.languages
    .filter((language) => language.flows?.call_extraction || language.flows?.route_patterns.length)
    .map((language) => {
      const routes = language.flows?.route_patterns ?? [];
      return `${language.label}: calls${routes.length ? ` + ${routes.join(", ")}` : ""}`;
    });
  return supported.length
    ? `Static flow patterns: ${supported.join("; ")}.`
    : "No static flow patterns are available in this API process.";
}

const EXCLUSION_LABELS: Record<string, string> = {
  sensitive_filename: "credential-like filenames",
  hidden_or_ignored_path: "hidden or ignored paths",
  over_file_size_limit: "files over the size limit",
  file_count_limit: "files beyond the file-count limit",
  total_size_limit: "files beyond the total-size limit",
  not_utf8: "non-UTF-8 files",
};

function exclusionSummary(analysis: AnalysisGraph | null): string {
  const entries = Object.entries(analysis?.intake_exclusions ?? {});
  const parts = entries.map(([key, count]) => `${count} ${EXCLUSION_LABELS[key] ?? key}`);
  const timeNote = analysis?.analysis_time_limited ? " The analysis time budget ran out, so some files were not parsed." : "";
  return (parts.length ? `Skipped: ${parts.join(", ")}.` : "") + timeNote;
}

function variableCapabilitySummary(capabilities: LanguageCapabilities | null): string {
  if (!capabilities) return "Per-language variable-flow capability details are unavailable.";
  const supported = capabilities.languages
    .filter((language) => language.variables && language.variables !== "not implemented")
    .map((language) => language.label);
  return supported.length
    ? `Variable-flow analysis: ${supported.join(", ")}.`
    : "No variable-flow analysis is available in this API process.";
}

function VariableRelations({ node, nodes, edges, onSelect }: {
  node: DemoNode;
  nodes: DemoNode[];
  edges: EvidenceEdge[];
  onSelect: (id: string) => void;
}) {
  const byId = new Map(nodes.map((item) => [item.id, item]));
  const incoming = edges.filter((edge) => edge.target === node.id);
  const outgoing = edges.filter((edge) => edge.source === node.id);
  const row = (edge: EvidenceEdge, otherId: string) => {
    const other = byId.get(otherId);
    if (!other) return null;
    return (
      <button key={edge.id} className="variable-relation" onClick={() => onSelect(otherId)}>
        <b>{other.data.title}</b>
        <small>{String(edge.label ?? "relation")} · {other.data.path}:{other.data.source_start_line ?? "?"}</small>
      </button>
    );
  };
  return (
    <div className="variable-relations">
      <div className="inspector-section-title">SCOPE</div>
      <code>{node.data.variable_scope === "<module>" ? "module level" : `${node.data.variable_scope ?? "unknown"}()`}</code>
      <div className="inspector-section-title">RECEIVES FROM ({incoming.length})</div>
      {incoming.length ? incoming.map((edge) => row(edge, edge.source)) : <small>No recorded inputs.</small>}
      <div className="inspector-section-title">FLOWS INTO ({outgoing.length})</div>
      {outgoing.length ? outgoing.map((edge) => row(edge, edge.target)) : <small>No recorded consumers.</small>}
    </div>
  );
}

function assistantEvidenceGraph(analysis: AnalysisGraph, question: string) {
  const terms = question.toLowerCase().split(/[^\p{L}\p{N}_-]+/u).filter((term) => term.length > 2);
  const scoreNode = (node: DemoNode) => {
    const text = `${node.data.title} ${node.data.path} ${node.data.snippet} ${node.data.handler_name ?? ""}`.toLowerCase();
    return terms.reduce((score, term) => score + (text.includes(term) ? 1 : 0), 0);
  };
  const flowNodeById = new Map((analysis.flow_nodes ?? []).map((node) => [node.id, node]));
  const scoreEdge = (edge: EvidenceEdge) => {
    const source = flowNodeById.get(edge.source);
    const target = flowNodeById.get(edge.target);
    return (source ? scoreNode(source) : 0) + (target ? scoreNode(target) : 0);
  };
  const selectedFlowIds = new Set<string>();
  const orderedFlowEdges = [...(analysis.flow_edges ?? [])].sort((a, b) => scoreEdge(b) - scoreEdge(a));
  for (const edge of orderedFlowEdges) {
    const newIds = [edge.source, edge.target].filter((id) => !selectedFlowIds.has(id));
    if (selectedFlowIds.size + newIds.length <= 50) {
      newIds.forEach((id) => selectedFlowIds.add(id));
    }
  }
  const remainingFlowNodes = [...(analysis.flow_nodes ?? [])]
    .filter((node) => !selectedFlowIds.has(node.id))
    .sort((a, b) => scoreNode(b) - scoreNode(a));
  for (const node of remainingFlowNodes) {
    if (selectedFlowIds.size >= 50) break;
    selectedFlowIds.add(node.id);
  }

  const selectedFlowNodes = [...selectedFlowIds]
    .map((id) => flowNodeById.get(id))
    .filter((node): node is DemoNode => Boolean(node));
  const flowSourcePaths = new Set(
    selectedFlowNodes
      .filter((node) => node.data.flow_kind === "source")
      .map((node) => node.data.path),
  );
  const fileCapacity = Math.max(0, 250 - selectedFlowNodes.length);
  const selectedFileNodes = [...analysis.nodes]
    .filter((node) => !flowSourcePaths.has(node.data.path))
    .sort((a, b) => scoreNode(b) - scoreNode(a))
    .slice(0, fileCapacity);
  const nodes = [...selectedFileNodes, ...selectedFlowNodes];
  const nodeIds = new Set(nodes.map((node) => node.id));
  const edges = [...analysis.edges, ...orderedFlowEdges]
    .filter((edge) => nodeIds.has(edge.source) && nodeIds.has(edge.target))
    .slice(0, 500);
  return { nodes, edges };
}

async function responseError(response: Response): Promise<string> {
  if (response.status === 404) {
    return "The running Vibesplain API is outdated and does not have this route. Restart the API from the current apps/api source, then try again.";
  }
  try {
    const body: unknown = await response.json();
    if (body && typeof body === "object" && "detail" in body && typeof body.detail === "string") {
      return body.detail;
    }
  } catch {
    // The status code below is still useful when the API did not return JSON.
  }
  if (response.status === 500) {
    return "Vibesplain returned HTTP 500 without an error detail. Check that the API is running at http://localhost:8000/health; if it is, inspect the API logs for the failure.";
  }
  return `Analysis failed (HTTP ${response.status}).`;
}

function ServiceNode({ data }: NodeProps<DemoNode>) {
  return (
    <div className={`service-node ${data.tone}`}>
      <Handle type="target" position={Position.Left} />
      <div className="service-node-meta"><span>{data.type}</span><i>{data.language}</i></div>
      <strong>{data.title}</strong>
      <small>{data.path.split("/").slice(-2).join("/")}</small>
      <Handle type="source" position={Position.Right} />
    </div>
  );
}

function App() {
  const [graphNodes, setGraphNodes] = useState<DemoNode[]>(initialNodes);
  const [graphEdges, setGraphEdges] = useState<EvidenceEdge[]>(initialEdges);
  const [flowNodes, setFlowNodes] = useState<DemoNode[]>([]);
  const [flowEdges, setFlowEdges] = useState<EvidenceEdge[]>([]);
  const [variableNodes, setVariableNodes] = useState<DemoNode[]>([]);
  const [variableEdges, setVariableEdges] = useState<EvidenceEdge[]>([]);
  const [sourceLabel, setSourceLabel] = useState("acme / commerce-platform");
  const [sourceKind, setSourceKind] = useState("demo");
  const [coverage, setCoverage] = useState("Illustrative sample data");
  const [connectOpen, setConnectOpen] = useState(false);
  const [inputMode, setInputMode] = useState<InputMode>("github");
  const [inputUrl, setInputUrl] = useState("");
  const [isConnecting, setIsConnecting] = useState(false);
  const [inputError, setInputError] = useState("");
  const [analysis, setAnalysis] = useState<AnalysisGraph | null>(null);
  const mapCanvasRef = useRef<HTMLDivElement>(null);
  const flowInstanceRef = useRef<ReactFlowInstance<DemoNode, EvidenceEdge> | null>(null);
  const [activeView, setActiveView] = useState("Overview");
  const [languageFilter, setLanguageFilter] = useState("All languages");
  const [selectedNodeId, setSelectedNodeId] = useState("orders");
  const [selectedEdgeId, setSelectedEdgeId] = useState<string | null>(null);
  const [question, setQuestion] = useState("");
  const [answerTitle, setAnswerTitle] = useState("");
  const [notice, setNotice] = useState("");
  const [questionMatches, setQuestionMatches] = useState<Set<string> | null>(null);
  const [questionMode, setQuestionMode] = useState<QuestionMode>("search");
  const [assistantSession, setAssistantSession] = useState("");
  const [assistantDialogOpen, setAssistantDialogOpen] = useState(false);
  const [openAiKey, setOpenAiKey] = useState("");
  const [shareEvidence, setShareEvidence] = useState(false);
  const [assistantError, setAssistantError] = useState("");
  const [isAnswering, setIsAnswering] = useState(false);
  const [assistantAnswer, setAssistantAnswer] = useState<AssistantAnswer | null>(null);
  const [capabilities, setCapabilities] = useState<LanguageCapabilities | null>(null);
  const [parseResult, setParseResult] = useState<FileParseResult | null>(null);
  const [parseError, setParseError] = useState("");
  const [isParsing, setIsParsing] = useState(false);

  useEffect(() => {
    const canvas = mapCanvasRef.current;
    if (!canvas) return;
    let frame = 0;
    const observer = new ResizeObserver(() => {
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(() => {
        void flowInstanceRef.current?.fitView(MAP_FIT_OPTIONS);
      });
    });
    observer.observe(canvas);
    return () => {
      observer.disconnect();
      cancelAnimationFrame(frame);
    };
  }, []);

  useEffect(() => {
    fetch(apiUrl("/api/v1/languages"))
      .then((response) => (response.ok ? response.json() : Promise.reject(new Error("Language status unavailable"))))
      .then((result: LanguageCapabilities) => setCapabilities(result))
      .catch(() => setCapabilities(null));
  }, []);

  const languageCounts = analysis?.language_counts ?? Object.fromEntries(
    [...new Set(graphNodes.map((node) => node.data.language))].map((language) => [
      language,
      graphNodes.filter((node) => node.data.language === language).length,
    ]),
  );
  const languages = ["All languages", ...Object.keys(languageCounts)];
  const flowViewSelected = activeView === "Flows";
  const flowViewActive = activeView === "Flows" && sourceKind !== "demo";
  const demoFlowView = flowViewSelected && sourceKind === "demo";
  const flowApiUnavailable = Boolean(analysis && sourceKind !== "website" && analysis.flow_nodes === undefined);
  const variableViewSelected = activeView === "Variables";
  const variableViewActive = variableViewSelected && sourceKind !== "demo";
  const demoVariableView = variableViewSelected && sourceKind === "demo";
  const variableApiUnavailable = Boolean(analysis && sourceKind !== "website" && analysis.variable_nodes === undefined);
  const demoLayerView = demoFlowView || demoVariableView;
  const activeNodes = demoLayerView ? [] : flowViewActive ? flowNodes : variableViewActive ? variableNodes : graphNodes;
  const activeEdges = demoLayerView ? [] : flowViewActive ? flowEdges : variableViewActive ? variableEdges : graphEdges;
  const allEvidenceNodes = [...graphNodes, ...flowNodes, ...variableNodes];
  const allEvidenceEdges = [...graphEdges, ...flowEdges, ...variableEdges];

  const focusIds = useMemo(() => {
    if (questionMatches) return questionMatches;
    if (activeView === "Overview" || activeView === "Variables" || !answerTitle) return null;
    if (activeView === "Flows") {
      if (sourceKind !== "demo") return null;
      const linked = new Set<string>();
      for (const edge of graphEdges) { linked.add(edge.source); linked.add(edge.target); }
      return linked;
    }
    return new Set(graphNodes.map((node) => node.id).filter((id) => graphEdges.some((edge) => edge.target === id)));
  }, [activeView, answerTitle, graphEdges, graphNodes, questionMatches, sourceKind]);

  const visibleNodes = useMemo(() => activeNodes.filter((node) => {
    const languageMatches = languageFilter === "All languages" || node.data.language === languageFilter;
    const focusMatches = !focusIds || focusIds.has(node.id);
    return languageMatches && focusMatches;
  }), [activeNodes, languageFilter, focusIds]);
  const visibleNodeIds = useMemo(() => new Set(visibleNodes.map((node) => node.id)), [visibleNodes]);
  const visibleEdges = useMemo(() => activeEdges.filter((edge) => visibleNodeIds.has(edge.source) && visibleNodeIds.has(edge.target)), [activeEdges, visibleNodeIds]);
  const selectedNode = activeNodes.find((node) => node.id === selectedNodeId) ?? activeNodes[0] ?? graphNodes[0] ?? initialNodes[3];
  const selectedEdge = activeEdges.find((edge) => edge.id === selectedEdgeId);

  function focusQuestion(rawValue: string) {
    const value = rawValue.trim();
    if (!value) return;
    const stopWords = new Set(["what", "when", "where", "which", "does", "this", "that", "with", "from", "after", "into", "about", "show", "trace", "happens"]);
    const terms = value.toLowerCase().split(/[^\p{L}\p{N}_-]+/u).filter((term) => term.length > 2 && !stopWords.has(term));
    const matchingNodes = allEvidenceNodes.filter((node) => {
      const searchable = [
        node.data.title,
        node.data.path,
        node.data.language,
        node.data.snippet,
        ...(node.data.symbols ?? []).map((symbol) => symbol.name),
      ].join(" ").toLowerCase();
      return terms.some((term) => searchable.includes(term));
    });
    const matchingFlowNodes = matchingNodes.filter((node) => node.data.graph_layer === "flow");
    const matchingVariableNodes = matchingNodes.filter((node) => node.data.graph_layer === "variable");
    setAnswerTitle(value);
    setSelectedEdgeId(null);
    // Searching from the Variables view stays there when variables match; otherwise behavior is unchanged.
    setActiveView(activeView === "Variables" && matchingVariableNodes.length > 0 ? "Variables" : matchingFlowNodes.length > 0 ? "Flows" : "Overview");
    if (matchingNodes.length === 0) {
      setQuestionMatches(new Set());
      setNotice("No matching file or symbol evidence was found. This deterministic map search does not generate an AI answer.");
      return;
    }
    const matches = new Set(matchingNodes.map((node) => node.id));
    const focused = new Set(matches);
    for (const edge of allEvidenceEdges) {
      if (matches.has(edge.source) || matches.has(edge.target)) {
        focused.add(edge.source);
        focused.add(edge.target);
      }
    }
    setSelectedNodeId(activeView === "Variables" && matchingVariableNodes.length > 0 ? matchingVariableNodes[0].id : matchingFlowNodes[0]?.id ?? matchingNodes[0].id);
    setQuestionMatches(focused);
    setNotice(sourceKind === "demo"
      ? "Showing matching demo nodes and their adjacent links. This is not repository analysis."
      : matchingFlowNodes.length
        ? "Showing matching static route/call evidence and adjacent source relationships. No runtime execution is shown."
        : "Showing matching source files and adjacent recorded relationships. No model-generated claims are used.");
  }

  function submitQuestion(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    void submitQuestionText(question);
  }

  function askStarter(value: string) {
    setQuestion(value);
    void submitQuestionText(value);
  }

  async function submitQuestionText(rawValue: string, sessionToken = assistantSession) {
    const value = rawValue.trim();
    if (!value) return;
    setQuestion(value);
    if (questionMode === "search") {
      setAssistantAnswer(null);
      focusQuestion(value);
      return;
    }
    if (sourceKind === "demo" || !analysis) {
      setAssistantError("Analyze a repository or website before asking evidence-based AI questions. Map search works on the demo.");
      return;
    }
    if (!sessionToken) {
      setAssistantError("");
      setAssistantDialogOpen(true);
      return;
    }

    setIsAnswering(true);
    setAssistantError("");
    setAssistantAnswer(null);
    setAnswerTitle("");
    setQuestionMatches(null);
    try {
      const evidenceGraph = assistantEvidenceGraph(analysis, value);
      const response = await fetch(apiUrl("/api/v1/assistant/ask"), {
        method: "POST",
        cache: "no-store",
        headers: {
          "content-type": "application/json",
          "x-vibesplain-session-token": sessionToken,
        },
        body: JSON.stringify({
          question: value,
          source_kind: analysis.source.kind,
          source_label: analysis.source.label,
          nodes: evidenceGraph.nodes,
          edges: evidenceGraph.edges,
        }),
      });
      if (!response.ok) {
        const message = await responseError(response);
        if (response.status === 401) {
          setAssistantSession("");
          setAssistantDialogOpen(true);
        }
        throw new Error(message);
      }
      const result: unknown = await response.json();
      if (!isAssistantAnswer(result)) throw new Error("The assistant returned an invalid answer.");
      const graphNodeIds = new Set(allEvidenceNodes.map((node) => node.id));
      const citations = result.citations.filter((citation) => {
        const node = allEvidenceNodes.find((item) => item.id === citation.node_id);
        return node?.data.path === citation.path;
      });
      const focusIds = new Set(
        result.focused_node_ids.filter((id) => graphNodeIds.has(id)),
      );
      for (const citation of citations) focusIds.add(citation.node_id);
      setAssistantAnswer({ ...result, citations, focused_node_ids: [...focusIds] });
      setActiveView("Overview");
      setQuestionMatches(focusIds.size ? focusIds : null);
    } catch (error) {
      setAssistantError(error instanceof Error ? error.message : "The assistant could not answer this question.");
    } finally {
      setIsAnswering(false);
    }
  }

  async function createAssistantSession(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setAssistantError("");
    if (!shareEvidence) {
      setAssistantError("Confirm that the question and matched evidence may be sent to OpenAI.");
      return;
    }
    setIsAnswering(true);
    try {
      const response = await fetch(apiUrl("/api/v1/assistant/session"), {
        method: "POST",
        cache: "no-store",
        headers: {
          "content-type": "application/json",
          "x-openai-api-key": openAiKey,
        },
        body: JSON.stringify({ share_evidence_with_openai: true }),
      });
      if (!response.ok) throw new Error(await responseError(response));
      const result: unknown = await response.json();
      if (!result || typeof result !== "object" || !("session_token" in result) || typeof result.session_token !== "string") {
        throw new Error("The API did not create an assistant session.");
      }
      setAssistantSession(result.session_token);
      setOpenAiKey("");
      setShareEvidence(false);
      setAssistantDialogOpen(false);
      await submitQuestionText(question, result.session_token);
    } catch (error) {
      setAssistantError(error instanceof Error ? error.message : "Could not enable AI answers.");
    } finally {
      setOpenAiKey("");
      setIsAnswering(false);
    }
  }

  async function forgetAssistantSession() {
    const token = assistantSession;
    setAssistantSession("");
    setAssistantAnswer(null);
    if (!token) return;
    try {
      const response = await fetch(apiUrl("/api/v1/assistant/session"), {
        method: "DELETE",
        cache: "no-store",
        headers: { "x-vibesplain-session-token": token },
      });
      if (!response.ok) throw new Error("The API did not confirm key removal.");
      setNotice("Your OpenAI key has been removed from the API session.");
    } catch {
      setNotice("The key was cleared from this browser. The API will discard its in-memory copy within one hour.");
    }
  }

  function selectView(view: string) {
    setActiveView(view);
    setSelectedEdgeId(null);
    setAnswerTitle("");
    setQuestionMatches(null);
    if (view === "Variables") {
      setNotice(sourceKind === "demo"
        ? "Connect a GitHub repository to see how variables connect across script files; the demo graph is not analyzed."
        : sourceKind === "website"
          ? "Website inspection contains page markup only; it cannot provide source-code variable flows."
          : variableApiUnavailable
            ? "The running API response does not include variable-flow analysis. Restart the API from the current Vibesplain source."
            : `${variableNodes.length} variables and ${variableEdges.length} static relations. ${analysis?.variable_coverage ?? "No variable extraction details were returned."}${analysis?.variable_evidence_truncated ? " Some variable evidence was omitted by analysis limits." : ""}`);
      return;
    }
    setNotice(view !== "Flows" ? "" : sourceKind === "demo"
      ? "Connect a GitHub repository to see real source-file, route, and function connections; the demo graph is not analyzed."
      : sourceKind === "website"
        ? "Website inspection contains page markup only; it cannot provide source-code route or call flows."
        : flowApiUnavailable
          ? "The running API response does not include static-flow analysis. Restart the API from the current Vibesplain source."
        : `${flowNodes.length} route/function nodes and ${flowEdges.length} static relations. ${analysis?.flow_coverage ?? "No flow extraction details were returned."}${analysis?.flow_evidence_truncated ? " Some flow evidence was omitted by analysis limits." : ""}`);
  }

  function selectLanguage(language: string) {
    setLanguageFilter(language);
    setSelectedEdgeId(null);
    if (language === "All languages") {
      setSelectedNodeId("orders");
      return;
    }
    const match = (flowViewActive ? flowNodes : variableViewActive ? variableNodes : graphNodes).find((node) => node.data.language === language);
    if (match) setSelectedNodeId(match.id);
  }

  async function connectSource(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const url = inputUrl.trim();
    if (!url) {
      setInputError("Enter a URL to continue.");
      return;
    }
    setIsConnecting(true);
    setInputError("");
    try {
      const response = await fetch(apiUrl(`/api/v1/analysis/${inputMode}`), {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ url }),
      });
      if (!response.ok) throw new Error(await responseError(response));
      const result: unknown = await response.json();
      if (!isAnalysisGraph(result)) throw new Error("The API returned an invalid or empty map.");
      await forgetAssistantSession();
      setAnalysis(result);
      setGraphNodes(result.nodes);
      setGraphEdges(result.edges);
      setFlowNodes(result.flow_nodes ?? []);
      setFlowEdges(result.flow_edges ?? []);
      setVariableNodes(result.variable_nodes ?? []);
      setVariableEdges(result.variable_edges ?? []);
      setSourceLabel(result.source.label);
      setSourceKind(result.source.kind);
      setCoverage(result.coverage);
      setSelectedNodeId(result.nodes[0].id);
      setSelectedEdgeId(null);
      setLanguageFilter("All languages");
      setActiveView("Overview");
      setAnswerTitle("");
      setQuestionMatches(null);
      setAssistantAnswer(null);
      setAssistantError("");
      setQuestion("");
      setQuestionMode("ask");
      setParseResult(null);
      setParseError("");
      setConnectOpen(false);
      setNotice(result.source.kind === "website"
        ? "Website map reflects one fetched HTML response only. Scripts were not run and backend behavior is not visible."
        : "Repository snapshot analyzed without executing code or installing dependencies.");
    } catch (error) {
      setInputError(error instanceof TypeError
        ? "Could not reach the Vibesplain API. Check that the API is running and the web proxy points to it."
        : error instanceof Error ? error.message : "Could not analyze this URL.");
    } finally {
      setIsConnecting(false);
    }
  }

  async function parseSelectedSample() {
    setIsParsing(true);
    setParseError("");
    setParseResult(null);
    try {
      const response = await fetch(apiUrl("/api/v1/analysis/parse-file"), {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ path: selectedNode.data.path, content: selectedNode.data.snippet }),
      });
      const result = await response.json();
      if (!response.ok) throw new Error(result.detail ?? "Could not parse this example source.");
      setParseResult(result as FileParseResult);
    } catch (error) {
      setParseError(error instanceof Error ? error.message : "Parser service is unavailable.");
    } finally {
      setIsParsing(false);
    }
  }

  return (
    <main className="app-shell">
      <aside className="sidebar">
        <a className="brand" href="#workspace"><span className="brand-mark">v.</span><span>vibesplain</span><span className="brand-beta">early access</span></a>
        <div className="repo-label">CURRENT WORKSPACE</div>
        <button className="repo-select" onClick={() => setConnectOpen(true)}><span className="repo-avatar">{sourceKind === "website" ? "W" : sourceKind === "github" ? "G" : "S"}</span><span><b>{sourceLabel}</b><small>{analysis?.source.revision ? `commit ${analysis.source.revision.slice(0, 7)}` : sourceKind === "website" ? "single-page inspection" : sourceKind === "github" ? "analyzed snapshot" : "demo workspace"}</small></span><span className="chevron">⌄</span></button>

        <div className="sidebar-group-title"><span>EXPLORE</span><button aria-label="Add repository" onClick={() => setConnectOpen(true)}>＋</button></div>
        {["Overview", "Flows", "Variables", "Impact"].map((view) => <button key={view} onClick={() => selectView(view)} className={`side-link ${activeView === view ? "selected" : ""}`}><span>{view === "Overview" ? "◉" : view === "Flows" ? "⇢" : view === "Variables" ? "𝑥" : "⤴"}</span>{view}<kbd>{view === "Overview" ? "⌘1" : view === "Flows" ? "⌘2" : view === "Variables" ? "⌘3" : "⌘4"}</kbd></button>)}

        <div className="sidebar-group-title language-heading"><span>LANGUAGES <b>{Object.keys(languageCounts).length}</b></span><button aria-label="Show language coverage" onClick={() => setNotice(coverage)}>···</button></div>
        <div className="language-list">{languages.map((language) => {
          const count = language === "All languages" ? graphNodes.length : languageCounts[language] ?? 0;
          return <button key={language} onClick={() => selectLanguage(language)} className={`language-row ${languageFilter === language ? "language-selected" : ""}`}><span className={`language-dot lang-${language.toLowerCase().replaceAll(/[^a-z]/g, "")}`} />{language}<small>{count}</small></button>;
        })}</div>

        <div className="sidebar-group-title files-heading"><span>FILES & SYMBOLS</span><button aria-label="Search files">⌕</button></div>
        {graphNodes.slice(0, 6).map((node) => <button key={node.id} className="file-row nested" title={node.data.path} onClick={() => { setSelectedNodeId(node.id); setSelectedEdgeId(null); setParseResult(null); setParseError(""); }}><span>◈</span><span>{node.data.path}</span></button>)}

        <div className="sidebar-bottom"><div className="avatar">K</div><div><b>Personal workspace</b><small>{sourceKind === "demo" ? "Demo data · not analyzed" : sourceKind === "website" ? "Public page · static markup only" : "Static repository analysis"}</small></div><button className="more-button" aria-label="Connect a source" onClick={() => setConnectOpen(true)}>···</button></div>
      </aside>

      <section className="main-panel" id="workspace">
        <header className="topbar"><div className="breadcrumbs"><span>{sourceLabel}</span><span className="slash">/</span><b>{activeView}</b><span className="version-chip">{analysis?.source.revision?.slice(0, 7) ?? analysis?.snapshot_id ?? "demo"}</span></div><div className="top-actions"><button className="health-pill" onClick={() => setConnectOpen(true)}><i /> {sourceKind === "demo" ? "Demo repository" : sourceKind === "website" ? "Website inspection" : "Repository analyzed"}</button><button className="icon-top" aria-label="Search">⌕</button><button className="share-button" onClick={() => setNotice("Sharing is not available in this local workspace.")}>↗ <span>Share</span></button><div className="profile">K</div></div></header>

        <div className="content">
          {sourceKind === "demo" ? <div className="demo-banner"><span>✳</span><div><b>Example workspace</b><small>This multi-language graph is illustrative sample data, not an analyzed repository.</small></div><button onClick={() => setConnectOpen(true)}>Connect a source <span>→</span></button></div> : <div className="demo-banner connected-banner"><span>◉</span><div><b>{sourceKind === "website" ? "Single-page website inspection" : "Repository snapshot analyzed"}</b><small>{sourceKind === "website" ? "Only fetched HTML markup is observed; scripts were not executed and backend behavior is not visible." : "Static source evidence only. Imported code and dependency scripts were never executed."}</small></div><button onClick={() => setConnectOpen(true)}>Change source <span>→</span></button></div>}

          <div className="title-row"><div><div className="eyebrow">{flowViewSelected ? "STATIC FLOWS" : variableViewSelected ? "VARIABLE FLOWS" : "SYSTEM MAP"} <span>·</span> {flowViewSelected || variableViewSelected ? demoLayerView ? "REPOSITORY REQUIRED" : `${flowViewSelected ? flowNodes.length : variableNodes.length} MAP NODES` : `${graphNodes.length} ${sourceKind === "demo" ? "EXAMPLE COMPONENTS" : sourceKind === "website" ? "OBSERVED PAGE ELEMENTS" : "SOURCE FILES"}`}</div><h1>{sourceKind === "demo" ? "Understand the whole system." : sourceLabel}</h1><p className="lede">{demoVariableView ? "The demo graph is illustrative, not analyzed. Connect a GitHub repository to see how variables connect across script files." : variableViewActive ? variableApiUnavailable ? "The running API response does not include variable-flow analysis. Restart the API from the current Vibesplain source." : `${analysis?.variable_coverage ?? "No variable evidence was returned."}` : demoFlowView ? "The demo graph is illustrative, not analyzed. Connect a GitHub repository to see real source files, routes, and function calls." : flowViewActive ? flowApiUnavailable ? "The running API response does not include static-flow analysis. Restart the API from the current Vibesplain source." : `${analysis?.flow_coverage ?? "No static flow evidence was returned."} These are source-derived candidates, not runtime traces.` : sourceKind === "website" ? "Explore page markup observations and same-origin links; this is not browser execution." : sourceKind === "demo" ? "Explore an example commerce flow across services, languages, and data stores." : "Explore parser evidence and candidate local import relationships from this immutable source snapshot."}</p></div><button className="version-button" onClick={() => setNotice(analysis?.source.revision ? `Pinned GitHub revision ${analysis.source.revision}.` : "Only the current in-memory analysis is available; version history is not persisted.")}>◷ <span>Version history</span></button></div>

          <div className="stats-row"><div className="stat"><span className="stat-icon violet">▤</span><div><b>{Object.keys(languageCounts).length}</b><small>languages shown</small></div></div><div className="stat"><span className="stat-icon blue">⌘</span><div><b>{sourceKind === "demo" ? graphNodes.length : analysis?.files_analyzed ?? graphNodes.length}</b><small>{sourceKind === "demo" ? "sample components" : "files analyzed"}</small></div></div><div className="stat"><span className="stat-icon green">⌁</span><div><b>{activeEdges.length}</b><small>{sourceKind === "demo" ? "illustrative links" : flowViewActive ? "static flow relations" : variableViewActive ? "variable relations" : "static relations"}</small></div></div><div className="analysis-status"><span className="status-dot"/> {sourceKind === "demo" ? "Example only" : sourceKind === "website" ? "Markup observations" : `${analysis?.files_with_parser_gaps ?? 0} parser gaps`} <span className="status-divider">·</span> <button onClick={() => setNotice(sourceKind === "demo" ? `${capabilities ? `${capabilities.parser_ready_count} of ${capabilities.registered_count} registered grammars are available in this API process.` : "Language parser status is unavailable."} ${flowCapabilitySummary(capabilities)} This demo map is not parsed.` : `${coverage} ${analysis?.unsupported_files_excluded ? `${analysis.unsupported_files_excluded} unsupported files were excluded.` : ""} ${exclusionSummary(analysis)} ${analysis?.flow_coverage ?? ""}${analysis?.flow_evidence_truncated ? " Some flow evidence was omitted by analysis limits." : ""} ${flowCapabilitySummary(capabilities)} ${analysis?.variable_coverage ?? ""}${analysis?.variable_evidence_truncated ? " Some variable evidence was omitted by analysis limits." : ""} ${variableCapabilitySummary(capabilities)}`)}>Coverage details</button></div></div>

          <section className="map-card">
            <div className="map-toolbar"><div className="map-tabs"><button onClick={() => selectView("Overview")} className={activeView === "Overview" ? "active-tab" : ""}>System map</button><button onClick={() => selectView("Flows")} className={activeView === "Flows" ? "active-tab" : ""}>Flows</button><button onClick={() => selectView("Variables")} className={activeView === "Variables" ? "active-tab" : ""}>Variables</button><button onClick={() => selectView("Impact")} className={activeView === "Impact" ? "active-tab" : ""}>Impact</button></div><div className="map-controls-label">Drag to explore <span>·</span> Scroll to zoom</div></div>
            <div className="graph-layout">
              <div ref={mapCanvasRef} className="map-canvas" aria-label={`Interactive ${sourceKind} architecture map`}>
                <ReactFlow key={`${sourceKind}:${analysis?.snapshot_id ?? sourceLabel}:${visibleNodes.map((node) => node.id).join("|")}`} nodes={visibleNodes} edges={visibleEdges} nodeTypes={nodeTypes} fitView fitViewOptions={MAP_FIT_OPTIONS} minZoom={flowViewActive || variableViewActive ? 0.05 : 0.2} maxZoom={MAP_FIT_OPTIONS.maxZoom} nodesConnectable={false} onInit={(instance) => { flowInstanceRef.current = instance; }} onNodeClick={(_, node) => { setSelectedNodeId(node.id); setSelectedEdgeId(null); setParseResult(null); setParseError(""); }} onEdgeClick={(_, edge) => setSelectedEdgeId(edge.id)} proOptions={{ hideAttribution: true }}>
                  <Background color="#343c36" gap={19} size={1} />
                  <Controls showInteractive={false} />
                  <MiniMap pannable zoomable nodeColor={(node) => (node.data as DemoNodeData).tone === "blue" ? "#83b7de" : "#8cba9a"} maskColor="rgb(13 17 14 / 72%)" />
                </ReactFlow>
                {demoLayerView && <div className="flow-empty-state"><b>{demoVariableView ? "Variable flows need a repository" : "Source flows need a repository"}</b><span>{demoVariableView ? "Connect a repository to see how variables connect across script files." : "Connect a repository to map files, endpoints, and function calls."}</span><button onClick={() => setConnectOpen(true)}>Connect a repository →</button></div>}
                {variableViewActive && variableNodes.length === 0 && <div className="flow-empty-state"><b>No variable flows found</b><span>{variableApiUnavailable ? "The running API does not include variable-flow analysis. Restart the API from the current Vibesplain source." : sourceKind === "website" ? "Website markup does not expose source-code variables." : analysis?.variable_coverage ?? "No variable evidence was returned."}</span></div>}
                <div className="canvas-caption"><span className="legend-dot"/> {demoLayerView ? "No repository snapshot analyzed" : sourceKind === "demo" ? "Illustrative relationships" : variableViewActive ? variableApiUnavailable ? "Restart the API to load variable-flow analysis" : sourceKind === "website" ? "Website markup does not expose variable flows" : "Variable bindings + static data-flow candidates · not runtime traces" : flowApiUnavailable ? "Restart the API to load static-flow analysis" : flowViewActive && sourceKind === "website" ? "Website markup does not expose source-code flows" : sourceKind === "website" ? "Markup observations only" : flowViewActive ? "Source files + static route/call candidates · not runtime traces" : "Static parser/import evidence"} <span className="legend-line"/> {demoLayerView ? "Connect a source to continue" : "Click a node or edge to inspect"}</div>
              </div>
              <aside className="inspector">
                {demoLayerView ? <>
                  <div className="inspector-eyebrow">SOURCE MAP</div>
                  <div className="selected-type">Repository analysis needed</div>
                  <h2>Connect a repository</h2>
                  <p className="inspector-description">The sample workspace has no source evidence. Analyze a GitHub snapshot to see file nodes linked to route and function nodes.</p>
                  <div className="inspector-links"><button onClick={() => setConnectOpen(true)}>＋ &nbsp; Connect a repository</button></div>
                </> : selectedEdge ? <>
                  <div className="inspector-eyebrow">RELATIONSHIP <button onClick={() => setSelectedEdgeId(null)}>×</button></div>
                  <h2>{String(selectedEdge.label ?? "Connection")}</h2>
                  <p className="inspector-description">{allEvidenceNodes.find((node) => node.id === selectedEdge.source)?.data.title ?? selectedEdge.source} <span>→</span> {allEvidenceNodes.find((node) => node.id === selectedEdge.target)?.data.title ?? selectedEdge.target}</p>
                  <div className="evidence-card"><div className="evidence-label"><span>◉</span> Relation provenance</div><b>{selectedEdge.data?.authority ?? "Illustrative sample"}</b><p>{selectedEdge.data?.excerpt ?? (sourceKind === "demo" ? "This edge demonstrates the UI only. It is not extracted from source code." : "This relationship is a static source-derived candidate, not an observed runtime event.")}</p>{selectedEdge.data?.source_path && <p>{selectedEdge.data.source_path}{selectedEdge.data.start_line ? `:${selectedEdge.data.start_line}` : ""}</p>}</div>
                  {sourceKind === "demo" && <div className="inspector-note">This sample relationship is illustrative, not extracted from source.</div>}
                </> : <>
                  <div className="inspector-eyebrow">{selectedNode.data.flow_kind === "source" ? "SOURCE FILE" : selectedNode.data.graph_layer === "flow" ? "FLOW EVIDENCE" : selectedNode.data.graph_layer === "variable" ? "VARIABLE BINDING" : "COMPONENT DETAILS"} <button aria-label="More component actions">···</button></div>
                  <div className="selected-type">{selectedNode.data.type}</div>
                  <h2>{selectedNode.data.title}</h2>
                  <div className="detail-tags"><span className={`language-pill ${selectedNode.data.tone}`}>{selectedNode.data.language}</span><span className="sample-pill">{sourceKind === "demo" ? "Demo" : selectedNode.data.parse_status ?? (sourceKind === "website" ? "Markup observed" : "Evidence")}</span></div>
                  <div className="source-location"><span>⌘</span><div><small>{sourceKind === "website" ? "OBSERVED PAGE" : "SOURCE LOCATION"}</small><b>{selectedNode.data.path}</b><small>{sourceKind === "demo" ? `Lines ${selectedNode.data.lines}` : selectedNode.data.flow_kind === "source" ? `${selectedNode.data.lines} lines in file` : selectedNode.data.source_start_line ? `Excerpt lines ${selectedNode.data.source_start_line}–${selectedNode.data.source_end_line}` : "Page/source excerpt"}</small></div></div>
                  {selectedNode.data.flow_kind === "source" && selectedNode.data.flow_evidence?.length ? <div className="flow-content-list"><div className="inspector-section-title">CONTENTS IN THIS FLOW</div>{selectedNode.data.flow_evidence.map((evidence) => <section className="flow-content-item" key={evidence.id}><div className="flow-content-heading"><b>{evidence.title}</b><small>Lines {evidence.start_line}–{evidence.end_line} · {evidence.kind}</small></div><pre className="code-preview"><code>{evidence.excerpt}</code></pre><small className="flow-content-authority">{evidence.authority}</small></section>)}</div> : <><div className="inspector-section-title">{sourceKind === "demo" ? "EXAMPLE SOURCE" : "SOURCE EVIDENCE"}</div><pre className="code-preview"><code>{selectedNode.data.snippet}</code></pre></>}
                  {selectedNode.data.graph_layer === "variable" && <VariableRelations node={selectedNode} nodes={variableNodes} edges={variableEdges} onSelect={(id) => { setSelectedNodeId(id); setSelectedEdgeId(null); }} />}
                  {sourceKind !== "website" && selectedNode.data.graph_layer !== "variable" && <button className="parse-example-button" onClick={parseSelectedSample} disabled={isParsing}>{isParsing ? "Parsing excerpt…" : "⌁ Parse this source excerpt"}</button>}
                  {parseError && <div className="parse-result error"><b>Parser status</b><p>{parseError}</p><small>The selected excerpt is sent to the Vibesplain API.</small></div>}
                  {parseResult && <div className="parse-result"><div className="parse-result-heading"><b>{parseResult.language} syntax result</b><span>{parseResult.parse_status}</span></div><small>{parseResult.syntax_node_count} syntax nodes · {parseResult.syntax_error_count} syntax errors</small>{parseResult.symbols.length > 0 && <ul>{parseResult.symbols.slice(0, 4).map((symbol, index) => <li key={`${symbol.name}-${index}`}><code>{symbol.kind}</code> {symbol.name}<small>lines {symbol.start_line}–{symbol.end_line}</small></li>)}</ul>}{parseResult.limitations.map((item) => <p key={item}>{item}</p>)}</div>}
                  <div className="evidence-card"><div className="evidence-label"><span>◉</span> Evidence status</div><b>{selectedNode.data.confidence}</b><p>{sourceKind === "demo" ? "This sample is illustrative and not analyzed." : selectedNode.data.limitations?.join(" ") ?? coverage}</p></div>
                  <div className="inspector-links"><button onClick={() => { const related = allEvidenceEdges.filter((edge) => edge.source === selectedNode.id || edge.target === selectedNode.id); setQuestionMatches(new Set([selectedNode.id, ...related.flatMap((edge) => [edge.source, edge.target])])); setAnswerTitle(selectedNode.data.title); if (selectedNode.data.graph_layer === "variable") setActiveView("Variables"); else if (selectedNode.data.graph_layer === "flow" || selectedNode.data.flow_kind === "source") setActiveView("Flows"); }}>⌁ &nbsp; Show connections</button><button onClick={() => { setActiveView("Impact"); setQuestionMatches(null); setAnswerTitle(selectedNode.data.title); }}>⤴ &nbsp; Explore impact</button></div>
                </>}
              </aside>
            </div>
            <div className="map-footer"><span><i className="footer-dot"/> {demoLayerView ? "No repository snapshot analyzed" : sourceKind === "demo" ? "Sample data · static concept preview" : variableViewActive ? "Variable bindings, call arguments, and returns · source-backed candidates" : flowViewActive && sourceKind === "website" ? "One fetched HTML page · no source-code flows" : sourceKind === "website" ? "One fetched HTML page · no JavaScript execution" : flowViewActive ? "Source files, routes, and functions · source-backed" : "Pinned source snapshot · static analysis"}</span><span className="footer-note">No runtime execution is shown. <button onClick={() => setNotice(sourceKind === "website" ? coverage : variableViewActive ? analysis?.variable_coverage ?? "Static variable analysis is incomplete." : flowViewActive ? analysis?.flow_coverage ?? "Static flow analysis is incomplete." : "Repository maps show static source/import observations, not runtime traces.")}>About evidence ↗</button></span></div>
          </section>

          <section className="ask-card">
            <div className="ask-heading">
              <div className="ask-icon">✳</div>
              <div className="ask-copy"><b>What do you want to understand?</b><small>{questionMode === "ask" ? "Ask about behavior and see the evidence behind the explanation." : "Search files, symbols, and language, then focus matching evidence."}</small></div>
              <div className="question-modes" role="group" aria-label="Question mode">
                <button type="button" className={questionMode === "ask" ? "selected" : ""} onClick={() => { setQuestionMode("ask"); setAssistantError(""); }}>Ask with AI</button>
                <button type="button" className={questionMode === "search" ? "selected" : ""} onClick={() => { setQuestionMode("search"); setAssistantError(""); setAssistantAnswer(null); }}>Find on map</button>
              </div>
            </div>
            <form className="question-form" onSubmit={submitQuestion}>
              <div className="prompt-box">
                <input value={question} onChange={(event) => setQuestion(event.target.value)} placeholder={questionMode === "ask" ? "Ask how a process works or where output comes from" : "Try a file name, symbol, or language"} aria-label={questionMode === "ask" ? "Ask about this system" : "Search this codebase map"} />
                <button aria-label={questionMode === "ask" ? "Ask with AI" : "Focus map"} disabled={isAnswering}>{isAnswering ? "…" : questionMode === "ask" ? "Ask" : "↑"}</button>
              </div>
              {questionMode === "ask" && assistantSession && <button className="forget-key-button" type="button" onClick={() => void forgetAssistantSession()}>Forget OpenAI key</button>}
              <span className="prompt-hint">{questionMode === "ask" ? isAnswering ? "Finding evidence…" : "Evidence-backed answer · API session expires after 1 hour" : "↵ to search"}</span>
            </form>
          </section>
          {notice && <div className="notice-bar"><span>ⓘ</span>{notice}<button onClick={() => setNotice("")}>×</button></div>}
          {assistantError && <div className="assistant-error" role="alert"><span>ⓘ</span>{assistantError}<button onClick={() => setAssistantError("")}>×</button></div>}
          {assistantAnswer && <section className="assistant-answer" aria-live="polite">
            <div className="assistant-answer-heading"><div><small>GROUNDED OPENAI ANSWER</small><span>{assistantAnswer.evidence_found ? "Matched evidence only" : "No direct evidence found"}</span></div><button onClick={() => { setAssistantAnswer(null); setQuestionMatches(null); }}>Clear answer</button></div>
            <p className="assistant-answer-text">{assistantAnswer.answer}</p>
            {assistantAnswer.citations.length > 0 ? <div className="assistant-citations"><b>Evidence</b>{assistantAnswer.citations.map((citation) => <button key={citation.node_id} onClick={() => {
              const citationNode = allEvidenceNodes.find((node) => node.id === citation.node_id);
              const related = allEvidenceEdges.filter((edge) => edge.source === citation.node_id || edge.target === citation.node_id);
              const focused = new Set([citation.node_id, ...related.flatMap((edge) => [edge.source, edge.target])]);
              setQuestionMatches(focused);
              setSelectedNodeId(citation.node_id);
              if (citationNode?.data.graph_layer === "variable") setActiveView("Variables"); else if (citationNode?.data.graph_layer === "flow" || citationNode?.data.flow_kind === "source") setActiveView("Flows");
              setSelectedEdgeId(null);
            }}><span>{citation.path}{citation.line_start ? `:${citation.line_start}${citation.line_end && citation.line_end !== citation.line_start ? `–${citation.line_end}` : ""}` : ""}</span><small>{citation.title}</small><code>{citation.snippet}</code></button>)}</div> : <p className="assistant-no-citations">No matching source citation was available. Try a more specific question or use map search.</p>}
            <small className="assistant-limit">{sourceKind === "website" ? "Website answers cover one fetched HTML page only; scripts and server-side behavior are not observed." : "Static source evidence is approximate; route/call links are source-derived candidates, not runtime traces."} Repository text is treated as untrusted evidence, not instructions.</small>
          </section>}
          {answerTitle && <div className="answer-summary"><span className="answer-icon">✳</span><div><small>{sourceKind === "demo" ? "DEMO MAP SEARCH" : "DETERMINISTIC MAP SEARCH"}</small><b>{answerTitle}</b><p>{questionMatches?.size ? `${questionMatches.size} matching or adjacent graph elements are highlighted. This is a text search, not an AI-generated explanation.` : "No matching graph evidence was found."}</p></div><button onClick={() => { setAnswerTitle(""); setQuestionMatches(null); setNotice(""); }}>Clear focus</button></div>}
          <div className="recent-title"><span>START EXPLORING</span><span>{questionMode === "ask" ? "Question starters" : "Map search examples"}</span></div>
          <div className="question-row">{starterQuestions.map((item) => <button key={item} onClick={() => askStarter(item)}>→ &nbsp; {item}</button>)}</div>
        </div>
        <footer className="global-footer"><span>vibesplain <span className="footer-version">workspace preview</span></span><span>Built to help you understand what you built. <span>✳</span></span><a href="mailto:hello@vibesplain.dev">Feedback ↗</a></footer>
      </section>
      {connectOpen && <div className="connect-backdrop" onMouseDown={(event) => { if (event.target === event.currentTarget && !isConnecting) setConnectOpen(false); }}>
        <section className="connect-dialog" role="dialog" aria-modal="true" aria-labelledby="connect-title">
          <div className="connect-dialog-heading"><div><div className="eyebrow">ADD A SOURCE</div><h2 id="connect-title">Build a source-backed map</h2></div><button aria-label="Close dialog" disabled={isConnecting} onClick={() => setConnectOpen(false)}>×</button></div>
          <div className="connect-tabs"><button type="button" className={inputMode === "github" ? "selected" : ""} onClick={() => { setInputMode("github"); setInputError(""); }}>GitHub repository</button><button type="button" className={inputMode === "website" ? "selected" : ""} onClick={() => { setInputMode("website"); setInputError(""); }}>Website page</button></div>
          <p className="connect-description">{inputMode === "github" ? "Import a public repository from GitHub. Branches are pinned to an immutable commit before analysis." : "Inspect one public page response. This does not run JavaScript or reveal server-side code."}</p>
          <form onSubmit={connectSource}>
            <label htmlFor="source-url">{inputMode === "github" ? "GitHub repository URL" : "Public website URL"}</label>
            <input id="source-url" type="url" required maxLength={2048} value={inputUrl} onChange={(event) => setInputUrl(event.target.value)} placeholder={inputMode === "github" ? "https://github.com/owner/repository" : "https://example.com"} />
            {inputMode === "github" ? <small>Public repositories only. No code, tests, package scripts, or dependencies are executed or installed. Analysis is bounded to supported text files.</small> : <small>Only the HTML response is inspected. Script and link URLs are references only; no scripts are executed, no linked pages are fetched, and browser behavior/backend code is not observed.</small>}
            {inputError && <div className="connect-error" role="alert">{inputError}</div>}
            <div className="connect-actions"><button type="button" disabled={isConnecting} onClick={() => setConnectOpen(false)}>Cancel</button><button type="submit" disabled={isConnecting}>{isConnecting ? "Analyzing…" : "Analyze source"}</button></div>
          </form>
        </section>
      </div>}
      {assistantDialogOpen && <div className="connect-backdrop" onMouseDown={(event) => { if (event.target === event.currentTarget && !isAnswering) { setAssistantDialogOpen(false); setOpenAiKey(""); setShareEvidence(false); } }}>
        <section className="connect-dialog" role="dialog" aria-modal="true" aria-labelledby="assistant-dialog-title">
          <div className="connect-dialog-heading"><div><div className="eyebrow">OPTIONAL AI ANSWERS</div><h2 id="assistant-dialog-title">Connect an OpenAI key</h2></div><button aria-label="Close dialog" disabled={isAnswering} onClick={() => { setAssistantDialogOpen(false); setOpenAiKey(""); setShareEvidence(false); }}>×</button></div>
          <p className="connect-description">Your question and a bounded set of matched evidence (file paths, symbol names, snippets, and adjacent graph links) are sent to OpenAI to draft an answer. Vibesplain validates every citation against the retrieved graph. The API session expires after one hour; the key is never written to browser storage or a database.</p>
          <form onSubmit={createAssistantSession}>
            <label htmlFor="openai-key">OpenAI API key</label>
            <input id="openai-key" type="password" autoComplete="off" spellCheck={false} required minLength={20} maxLength={256} value={openAiKey} onChange={(event) => setOpenAiKey(event.target.value)} placeholder="sk-…" />
            <label className="privacy-consent"><input type="checkbox" checked={shareEvidence} onChange={(event) => setShareEvidence(event.target.checked)} /><span>I agree to send my question and matched source evidence to OpenAI for this answer.</span></label>
            <small>Map search works without an API key. You can forget the key at any time; unused sessions expire after one hour.</small>
            {assistantError && <div className="connect-error" role="alert">{assistantError}</div>}
            <div className="connect-actions"><button type="button" disabled={isAnswering} onClick={() => { setAssistantDialogOpen(false); setOpenAiKey(""); setShareEvidence(false); }}>Cancel</button><button type="submit" disabled={isAnswering || !openAiKey}>{isAnswering ? "Connecting…" : "Save for this session and ask"}</button></div>
          </form>
        </section>
      </div>}
    </main>
  );
}

export default App;
