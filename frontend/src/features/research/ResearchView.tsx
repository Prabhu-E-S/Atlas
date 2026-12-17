import { ArrowsClockwise } from "@phosphor-icons/react/dist/icons/ArrowsClockwise";
import { BookOpen } from "@phosphor-icons/react/dist/icons/BookOpen";
import { FileText } from "@phosphor-icons/react/dist/icons/FileText";
import { FolderOpen } from "@phosphor-icons/react/dist/icons/FolderOpen";
import { MagnifyingGlass } from "@phosphor-icons/react/dist/icons/MagnifyingGlass";
import { Sparkle } from "@phosphor-icons/react/dist/icons/Sparkle";
import { Trash } from "@phosphor-icons/react/dist/icons/Trash";
import { UploadSimple } from "@phosphor-icons/react/dist/icons/UploadSimple";
import { useCallback, useEffect, useState } from "react";
import {
  ApiClientError,
  askDocuments,
  deleteDocument,
  fetchDocumentCapabilities,
  fetchDocumentDetail,
  fetchDocuments,
  fetchProjects,
  importLocalPath,
  reindexDocument,
  searchDocuments,
  uploadDocument,
  type DocumentAskResponse,
  type DocumentCapabilityStatus,
  type DocumentCitation,
  type DocumentDetailResponse,
  type DocumentSearchResponse,
  type DocumentSummary,
  type ProjectRecord,
} from "../../services/api";

type QueryMode = "search" | "ask";

export function ResearchView() {
  const [capabilities, setCapabilities] =
    useState<DocumentCapabilityStatus | null>(null);
  const [documents, setDocuments] = useState<DocumentSummary[]>([]);
  const [projects, setProjects] = useState<ProjectRecord[]>([]);
  const [selectedDocId, setSelectedDocId] = useState<string | null>(null);
  const [detail, setDetail] = useState<DocumentDetailResponse | null>(null);
  const [highlightedChunkId, setHighlightedChunkId] = useState<string | null>(
    null,
  );

  const [loading, setLoading] = useState(true);
  const [detailLoading, setDetailLoading] = useState(false);
  const [busyDocId, setBusyDocId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  // Import forms
  const [importTab, setImportTab] = useState<"none" | "upload" | "path">("none");
  const [uploadFile, setUploadFile] = useState<File | null>(null);
  const [uploadTitle, setUploadTitle] = useState("");
  const [uploadProjectId, setUploadProjectId] = useState("");
  const [replaceDocId, setReplaceDocId] = useState("");
  const [localPath, setLocalPath] = useState("");
  const [importing, setImporting] = useState(false);

  // Search & Cited Q&A
  const [queryMode, setQueryMode] = useState<QueryMode>("search");
  const [queryText, setQueryText] = useState("");
  const [filterProjectId, setFilterProjectId] = useState("");
  const [filterType, setFilterType] = useState("");
  const [searching, setSearching] = useState(false);
  const [searchResult, setSearchResult] =
    useState<DocumentSearchResponse | null>(null);
  const [askResult, setAskResult] = useState<DocumentAskResponse | null>(null);

  const loadWorkspace = useCallback(async (signal?: AbortSignal) => {
    setLoading(true);
    setError(null);
    try {
      const [capRes, docsRes, projRes] = await Promise.all([
        fetchDocumentCapabilities({ signal }),
        fetchDocuments({ limit: 30, offset: 0 }, { signal }),
        fetchProjects({ limit: 30, offset: 0 }, { signal }).catch(() => ({
          items: [] as ProjectRecord[],
          total: 0,
          limit: 30,
          offset: 0,
          has_more: false,
        })),
      ]);
      setCapabilities(capRes);
      setDocuments(docsRes.items);
      setProjects(projRes.items);
      setSelectedDocId((prev) =>
        docsRes.items.some((d) => d.id === prev)
          ? prev
          : docsRes.items[0]?.id ?? null,
      );
    } catch (err) {
      if (err instanceof ApiClientError && err.isAborted) return;
      setError(
        err instanceof ApiClientError
          ? `${err.message} (${err.code})`
          : "Unable to load local document library.",
      );
    } finally {
      setLoading(false);
    }
  }, []);

  const loadDetail = useCallback(async (docId: string, signal?: AbortSignal) => {
    setDetailLoading(true);
    try {
      const res = await fetchDocumentDetail(
        docId,
        { limit: 50, offset: 0 },
        { signal },
      );
      setDetail(res);
    } catch (err) {
      if (err instanceof ApiClientError && err.isAborted) return;
      setError(
        err instanceof ApiClientError
          ? err.message
          : "Unable to load document preview.",
      );
    } finally {
      setDetailLoading(false);
    }
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    void loadWorkspace(controller.signal);
    return () => controller.abort();
  }, [loadWorkspace]);

  useEffect(() => {
    if (!selectedDocId) {
      setDetail(null);
      return;
    }
    const controller = new AbortController();
    void loadDetail(selectedDocId, controller.signal);
    return () => controller.abort();
  }, [selectedDocId, loadDetail]);

  const handleUploadSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!uploadFile || importing) return;
    setImporting(true);
    setError(null);
    try {
      const created = await uploadDocument({
        file: uploadFile,
        title: uploadTitle.trim() || undefined,
        project_id: uploadProjectId || undefined,
        document_id: replaceDocId || undefined,
      });
      setUploadFile(null);
      setUploadTitle("");
      setReplaceDocId("");
      setImportTab("none");
      await loadWorkspace();
      setSelectedDocId(created.document.id);
      setDetail(created);
    } catch (err) {
      setError(
        err instanceof ApiClientError
          ? `${err.message} (${err.code})`
          : "Upload failed.",
      );
    } finally {
      setImporting(false);
    }
  };

  const handleImportPathSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!localPath.trim() || importing) return;
    setImporting(true);
    setError(null);
    try {
      const created = await importLocalPath({
        file_path: localPath.trim(),
        title: uploadTitle.trim() || undefined,
        project_id: uploadProjectId || undefined,
      });
      setLocalPath("");
      setUploadTitle("");
      setImportTab("none");
      await loadWorkspace();
      setSelectedDocId(created.document.id);
      setDetail(created);
    } catch (err) {
      setError(
        err instanceof ApiClientError
          ? `${err.message} (${err.code})`
          : "Path import failed.",
      );
    } finally {
      setImporting(false);
    }
  };

  const handleReindex = async (docId: string) => {
    if (busyDocId) return;
    setBusyDocId(docId);
    setError(null);
    try {
      const updated = await reindexDocument(docId);
      await loadWorkspace();
      if (selectedDocId === docId) setDetail(updated);
    } catch (err) {
      setError(
        err instanceof ApiClientError
          ? `${err.message} (${err.code})`
          : "Re-index failed.",
      );
    } finally {
      setBusyDocId(null);
    }
  };

  const handleDelete = async (docId: string) => {
    if (busyDocId) return;
    setBusyDocId(docId);
    setError(null);
    try {
      await deleteDocument(docId);
      setDocuments((prev) => prev.filter((d) => d.id !== docId));
      if (selectedDocId === docId) {
        setSelectedDocId(null);
        setDetail(null);
      }
    } catch (err) {
      setError(
        err instanceof ApiClientError
          ? `${err.message} (${err.code})`
          : "Failed to delete document.",
      );
    } finally {
      setBusyDocId(null);
    }
  };

  const handleQuerySubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!queryText.trim() || searching) return;
    setSearching(true);
    setError(null);
    try {
      if (queryMode === "search") {
        const res = await searchDocuments({
          query: queryText.trim(),
          limit: 6,
          project_id: filterProjectId || undefined,
          file_types: filterType ? [filterType] : [],
        });
        setSearchResult(res);
        setAskResult(null);
      } else {
        const res = await askDocuments({
          question: queryText.trim(),
          limit: 5,
          project_id: filterProjectId || undefined,
        });
        setAskResult(res);
        setSearchResult(null);
      }
    } catch (err) {
      setError(
        err instanceof ApiClientError
          ? `${err.message} (${err.code})`
          : "Retrieval request failed.",
      );
    } finally {
      setSearching(false);
    }
  };

  const handlePreviewCitation = (citation: DocumentCitation) => {
    setHighlightedChunkId(citation.chunk_id);
    setSelectedDocId(citation.document_id);
  };

  const activeCitations =
    askResult?.citations ?? searchResult?.matches ?? [];

  return (
    <div className="atlas-content">
      <header className="atlas-hero-row">
        <div>
          <h1 className="atlas-page-title">Research</h1>
          <p className="atlas-page-subtitle">
            Local PDF, DOCX, Markdown &amp; text indexing with grounded citations
          </p>
        </div>
        <div className="atlas-topbar-actions">
          {capabilities && (
            <span
              className={`atlas-tag ${
                capabilities.embedding_status === "reachable" ? "green" : "warm"
              }`}
            >
              {capabilities.embedding_model} • {capabilities.vector_backend}
            </span>
          )}
          <button
            type="button"
            className="atlas-btn atlas-btn-elevated"
            onClick={() =>
              setImportTab((prev) => (prev === "path" ? "none" : "path"))
            }
          >
            <FolderOpen size={15} weight="bold" />
            Import Path
          </button>
          <button
            type="button"
            className="atlas-btn atlas-btn-light"
            onClick={() =>
              setImportTab((prev) => (prev === "upload" ? "none" : "upload"))
            }
          >
            <UploadSimple size={15} weight="bold" />
            Upload Document
          </button>
        </div>
      </header>

      {error && (
        <div className="atlas-error-banner" role="alert">
          <div className="atlas-error-banner-text">
            <span className="atlas-error-banner-title">Research error</span>
            <span className="atlas-error-banner-desc">{error}</span>
          </div>
          <button
            type="button"
            className="atlas-btn atlas-btn-elevated"
            onClick={() => setError(null)}
          >
            Dismiss
          </button>
        </div>
      )}

      {importTab === "upload" && (
        <form className="atlas-card" onSubmit={(e) => void handleUploadSubmit(e)}>
          <h2 className="atlas-card-title">Upload Local File</h2>
          <p className="atlas-card-subtitle">
            Supported: PDF, DOCX, Markdown (.md), TXT • Stored locally outside Git
          </p>
          <div className="atlas-form-grid">
            <label className="atlas-field">
              <span>Document File</span>
              <input
                type="file"
                accept=".pdf,.docx,.md,.markdown,.txt"
                onChange={(e) => setUploadFile(e.target.files?.[0] ?? null)}
              />
            </label>
            <label className="atlas-field">
              <span>Title (optional)</span>
              <input
                type="text"
                value={uploadTitle}
                placeholder="Defaults to filename"
                onChange={(e) => setUploadTitle(e.target.value)}
              />
            </label>
            <label className="atlas-field">
              <span>Project Link (optional)</span>
              <select
                value={uploadProjectId}
                onChange={(e) => setUploadProjectId(e.target.value)}
              >
                <option value="">No project</option>
                {projects.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name}
                  </option>
                ))}
              </select>
            </label>
            <label className="atlas-field">
              <span>Update Existing Document (optional)</span>
              <select
                value={replaceDocId}
                onChange={(e) => setReplaceDocId(e.target.value)}
              >
                <option value="">New document</option>
                {documents.map((d) => (
                  <option key={d.id} value={d.id}>
                    {d.title} (v{d.version_number})
                  </option>
                ))}
              </select>
            </label>
          </div>
          <div className="atlas-topbar-actions">
            <button
              type="submit"
              className="atlas-btn atlas-btn-light"
              disabled={!uploadFile || importing}
            >
              {importing ? "Indexing..." : "Upload & Index"}
            </button>
            <button
              type="button"
              className="atlas-btn atlas-btn-elevated"
              onClick={() => setImportTab("none")}
            >
              Cancel
            </button>
          </div>
        </form>
      )}

      {importTab === "path" && (
        <form
          className="atlas-card"
          onSubmit={(e) => void handleImportPathSubmit(e)}
        >
          <h2 className="atlas-card-title">Import from Allowlisted Local Directory</h2>
          <p className="atlas-card-subtitle">
            Only explicit files inside configured DOCUMENT_IMPORT_ROOTS are allowed
          </p>
          <div className="atlas-form-grid">
            <label className="atlas-field">
              <span>Local File Path</span>
              <input
                type="text"
                required
                value={localPath}
                placeholder="D:\\Projects\\Atlas\\data\\imports\\notes.md"
                onChange={(e) => setLocalPath(e.target.value)}
              />
            </label>
            <label className="atlas-field">
              <span>Title (optional)</span>
              <input
                type="text"
                value={uploadTitle}
                placeholder="Optional display title"
                onChange={(e) => setUploadTitle(e.target.value)}
              />
            </label>
            <label className="atlas-field">
              <span>Project Link (optional)</span>
              <select
                value={uploadProjectId}
                onChange={(e) => setUploadProjectId(e.target.value)}
              >
                <option value="">No project</option>
                {projects.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name}
                  </option>
                ))}
              </select>
            </label>
          </div>
          <div className="atlas-topbar-actions">
            <button
              type="submit"
              className="atlas-btn atlas-btn-light"
              disabled={!localPath.trim() || importing}
            >
              {importing ? "Importing..." : "Import & Index"}
            </button>
            <button
              type="button"
              className="atlas-btn atlas-btn-elevated"
              onClick={() => setImportTab("none")}
            >
              Cancel
            </button>
          </div>
        </form>
      )}

      <div className="atlas-split-grid">
        <aside className="atlas-card" aria-label="Document library">
          <div className="atlas-card-header">
            <h2 className="atlas-card-title">Document Library</h2>
            <span className="atlas-tag">{documents.length}</span>
          </div>

          {loading ? (
            <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
              <div className="atlas-skeleton" />
              <div className="atlas-skeleton" style={{ width: "80%" }} />
            </div>
          ) : documents.length === 0 ? (
            <div className="atlas-empty-box">
              <p className="atlas-empty-title">No local documents imported</p>
              <p className="atlas-empty-desc">
                Upload a PDF, DOCX, Markdown, or text file to index passages and search with local embeddings.
              </p>
            </div>
          ) : (
            <div className="atlas-history-list">
              {documents.map((doc) => {
                const active = doc.id === selectedDocId;
                const rowBusy = busyDocId === doc.id;
                return (
                  <div
                    key={doc.id}
                    className={`atlas-history-row ${active ? "active" : ""}`}
                  >
                    <button
                      type="button"
                      className="atlas-history-select"
                      onClick={() => {
                        setHighlightedChunkId(null);
                        setSelectedDocId(doc.id);
                      }}
                    >
                      <span
                        style={{
                          display: "flex",
                          alignItems: "center",
                          gap: 6,
                          minWidth: 0,
                        }}
                      >
                        <FileText size={14} color="var(--accent-warm)" />
                        <span className="atlas-history-title">{doc.title}</span>
                      </span>
                      <span className="atlas-tag-muted">
                        {doc.file_extension} • v{doc.version_number} •{" "}
                        {doc.chunk_count} chunks • {doc.embedding_status}
                      </span>
                    </button>

                    <div style={{ display: "flex", gap: 4 }}>
                      <button
                        type="button"
                        className="atlas-history-delete"
                        style={{ opacity: 1 }}
                        aria-label={`Re-index ${doc.title}`}
                        title="Rebuild local embeddings"
                        disabled={rowBusy}
                        onClick={() => void handleReindex(doc.id)}
                      >
                        <ArrowsClockwise size={13} weight="bold" />
                      </button>
                      <button
                        type="button"
                        className="atlas-history-delete"
                        style={{ opacity: 1 }}
                        aria-label={`Delete document ${doc.title}`}
                        title="Delete document"
                        disabled={rowBusy}
                        onClick={() => void handleDelete(doc.id)}
                      >
                        <Trash size={13} weight="bold" />
                      </button>
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </aside>

        <div className="atlas-equa-left">
          <section className="atlas-card" aria-label="Search and cited answers">
            <div className="atlas-card-header">
              <div>
                <h2 className="atlas-card-title">Search &amp; Cited Q&amp;A</h2>
                <p className="atlas-card-subtitle">
                  Hybrid retrieval separates retrieved verbatim passages from local synthesis
                </p>
              </div>
              <div style={{ display: "flex", gap: 6 }}>
                <button
                  type="button"
                  className={`atlas-btn ${
                    queryMode === "search" ? "atlas-btn-light" : "atlas-btn-elevated"
                  }`}
                  style={{ padding: "5px 11px", fontSize: "0.76rem" }}
                  onClick={() => setQueryMode("search")}
                >
                  <MagnifyingGlass size={13} weight="bold" />
                  Search Passages
                </button>
                <button
                  type="button"
                  className={`atlas-btn ${
                    queryMode === "ask" ? "atlas-btn-light" : "atlas-btn-elevated"
                  }`}
                  style={{ padding: "5px 11px", fontSize: "0.76rem" }}
                  onClick={() => setQueryMode("ask")}
                >
                  <Sparkle size={13} weight="bold" />
                  Ask with Citations
                </button>
              </div>
            </div>

            <form
              className="atlas-research-query-form"
              onSubmit={(e) => void handleQuerySubmit(e)}
            >
              <input
                type="text"
                aria-label="Search documents query"
                placeholder={
                  queryMode === "search"
                    ? "Search imported passages by concept or keyword..."
                    : "Ask a question grounded in your documents..."
                }
                value={queryText}
                onChange={(e) => setQueryText(e.target.value)}
              />
              <select
                aria-label="Filter by project"
                value={filterProjectId}
                onChange={(e) => setFilterProjectId(e.target.value)}
              >
                <option value="">All projects</option>
                {projects.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name}
                  </option>
                ))}
              </select>
              {queryMode === "search" && (
                <select
                  aria-label="Filter by format"
                  value={filterType}
                  onChange={(e) => setFilterType(e.target.value)}
                >
                  <option value="">All formats</option>
                  <option value="pdf">PDF</option>
                  <option value="docx">DOCX</option>
                  <option value="md">Markdown</option>
                  <option value="txt">TXT</option>
                </select>
              )}
              <button
                type="submit"
                className="atlas-btn atlas-btn-light"
                disabled={searching || !queryText.trim()}
              >
                {searching
                  ? "Running..."
                  : queryMode === "search"
                    ? "Search"
                    : "Ask ATLAS"}
              </button>
            </form>

            {(searchResult || askResult) && (
              <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
                <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
                  <span
                    className={`atlas-tag ${
                      (askResult?.search_mode ?? searchResult?.search_mode) ===
                      "hybrid"
                        ? "green"
                        : "warm"
                    }`}
                  >
                    mode: {askResult?.search_mode ?? searchResult?.search_mode}
                  </span>
                  <span className="atlas-tag">
                    vector: {askResult?.vector_backend ?? searchResult?.vector_backend}
                  </span>
                  {searchResult?.embedding_dimension && (
                    <span className="atlas-tag">
                      dim: {searchResult.embedding_dimension}
                    </span>
                  )}
                </div>

                {(askResult?.warning ?? searchResult?.warning) && (
                  <div className="atlas-error-banner" role="status">
                    <span className="atlas-error-banner-desc">
                      {askResult?.warning ?? searchResult?.warning}
                    </span>
                  </div>
                )}

                {askResult && (
                  <div className="atlas-synthesis-box" aria-label="Model synthesis">
                    <div className="atlas-light-header">
                      <strong style={{ fontSize: "0.84rem" }}>
                        Model Synthesis ({askResult.model})
                      </strong>
                      <span className="atlas-tag warm">generated synthesis</span>
                    </div>
                    <p className="atlas-synthesis-text">{askResult.synthesis}</p>
                  </div>
                )}

                {activeCitations.length === 0 ? (
                  <p className="atlas-empty-desc">
                    No matching passages found for the active filters.
                  </p>
                ) : (
                  <div className="atlas-briefing-list">
                    {activeCitations.map((c) => (
                      <div key={c.chunk_id} className="atlas-evidence-item">
                        <div className="atlas-light-header">
                          <span className="atlas-briefing-left">
                            <span className="atlas-tag green">
                              {c.citation_label}
                            </span>
                            <strong style={{ fontSize: "0.85rem" }}>
                              {c.document_title}
                            </strong>
                          </span>
                          <div style={{ display: "flex", gap: 6, alignItems: "center" }}>
                            <span className="atlas-tag">{c.source_location}</span>
                            <span className="atlas-tag-muted">
                              score {c.score.toFixed(2)}
                            </span>
                            <button
                              type="button"
                              className="atlas-btn atlas-btn-elevated"
                              style={{ padding: "3px 9px", fontSize: "0.73rem" }}
                              onClick={() => handlePreviewCitation(c)}
                            >
                              <BookOpen size={12} />
                              Preview
                            </button>
                          </div>
                        </div>
                        <p className="atlas-citation-excerpt">{c.excerpt}</p>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            )}
          </section>

          <section className="atlas-card" aria-label="Document preview">
            <div className="atlas-card-header">
              <div>
                <h2 className="atlas-card-title">
                  {detail ? detail.document.title : "Safe Document Preview"}
                </h2>
                <p className="atlas-card-subtitle">
                  {detail
                    ? `${detail.document.original_filename} • ${detail.total_chunks} chunks • ${detail.document.vector_backend ?? "unindexed"}`
                    : "Select a document or click Preview on a citation to inspect source passages"}
                </p>
              </div>
              {detail?.document.embedding_dimension && (
                <span className="atlas-tag green">
                  {detail.document.embedding_model} ({detail.document.embedding_dimension}d)
                </span>
              )}
            </div>

            {detailLoading ? (
              <div className="atlas-skeleton" />
            ) : !detail ? (
              <div className="atlas-empty-box">
                <p className="atlas-empty-title">No document selected</p>
                <p className="atlas-empty-desc">
                  Extracted chunks preserve exact page numbers, Markdown/DOCX headings, and paragraph positions.
                </p>
              </div>
            ) : (
              <div className="atlas-chunk-list">
                {detail.chunks.map((chunk) => {
                  const isHighlighted = chunk.chunk_id === highlightedChunkId;
                  return (
                    <div
                      key={chunk.chunk_id}
                      className={`atlas-evidence-item ${
                        isHighlighted ? "atlas-chunk-highlight" : ""
                      }`}
                    >
                      <div className="atlas-light-header">
                        <span className="atlas-tag">{chunk.source_location}</span>
                        <div style={{ display: "flex", gap: 6 }}>
                          <span className="atlas-tag-muted">
                            #{chunk.chunk_index}
                          </span>
                          <span
                            className={`atlas-tag ${
                              chunk.has_embedding ? "green" : "warm"
                            }`}
                          >
                            {chunk.has_embedding ? "embedded" : "pending"}
                          </span>
                        </div>
                      </div>
                      <p className="atlas-chunk-content">{chunk.content}</p>
                    </div>
                  );
                })}
              </div>
            )}
          </section>
        </div>
      </div>
    </div>
  );
}
