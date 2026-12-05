/**
 * Knowledge-base model configuration — instance-wide.
 *
 * Moved out of the knowledge-base page drawer: the settings decide which
 * embedding / OCR / rerank / graph / small models every knowledge base uses,
 * so they belong next to the other model configuration tabs.
 */
import { useCallback, useEffect, useRef, useState } from "react";
import {
  Alert,
  App,
  Button,
  Card,
  Modal,
  Progress,
  Radio,
  Select,
  Spin,
  Switch,
  Typography,
} from "antd";
import { Check, Download, RefreshCw, X } from "lucide-react";
import { useTranslation } from "react-i18next";
import { useNavigate } from "react-router-dom";
import cx from "classnames";

import {
  knowledgeBasesApi,
  type KnowledgeCapability,
  type KnowledgeGraphOptions,
  type KnowledgeOnnxModel,
  type KnowledgeRerankOptions,
} from "../../../../api/modules/knowledgeBases";
import { apiErrorMessage } from "../../../../utils/apiError";
import { formatSizeGb } from "../../../../utils/embeddingDownload";
// The inner controls keep the knowledge-base settings look; only the page
// layout around them is new.
import kbStyles from "../../../KnowledgeBases/index.module.less";
import styles from "./KnowledgeSettingsPanel.module.less";

interface RemoteProvider {
  provider_id: string;
  provider_name: string;
  models: { id: string; name: string }[];
}

function ReadinessRow({
  label,
  ok,
  okText,
  failText,
}: {
  label: string;
  ok: boolean;
  okText: string;
  failText: string;
}) {
  return (
    <div className={kbStyles.onnxReadinessRow}>
      <span className={kbStyles.onnxReadinessLabel}>{label}</span>
      {ok ? (
        <Check size={13} color="var(--fn-color-success)" />
      ) : (
        <X size={13} color="var(--fn-color-warning)" />
      )}
      <Typography.Text type={ok ? "success" : "warning"}>
        {ok ? okText : failText}
      </Typography.Text>
    </div>
  );
}

export function KnowledgeSettingsPanel() {
  const { t } = useTranslation();
  const { modal, message } = App.useApp();
  const navigate = useNavigate();

  const [capability, setCapability] = useState<KnowledgeCapability | null>(
    null,
  );
  const [loading, setLoading] = useState(true);
  const [optionsLoading, setOptionsLoading] = useState(false);
  const [saving, setSaving] = useState(false);

  // Vector model
  const [enabled, setEnabled] = useState(false);
  const [backend, setBackend] = useState<"onnx" | "remote">("onnx");
  const [model, setModel] = useState<string>();
  const [providerId, setProviderId] = useState<string>();
  const [catalog, setCatalog] = useState<KnowledgeOnnxModel[]>([]);
  const [remoteProviders, setRemoteProviders] = useState<RemoteProvider[]>([]);
  const [onnxExpanded, setOnnxExpanded] = useState(false);
  const [onnxExpanding, setOnnxExpanding] = useState(false);
  const onnxExpandedRef = useRef(false);
  const [onnxProbe, setOnnxProbe] = useState<{
    ok: boolean;
    latency_ms?: number | null;
    dim?: number | null;
    error?: string | null;
  } | null>(null);
  const [onnxProbing, setOnnxProbing] = useState(false);

  // ONNX download progress
  const [onnxDownloading, setOnnxDownloading] = useState(false);
  const [downloadProgressOpen, setDownloadProgressOpen] = useState(false);
  const [downloadProgress, setDownloadProgress] = useState(0);
  const [downloadProgressLabel, setDownloadProgressLabel] = useState("");
  const [downloadProgressModel, setDownloadProgressModel] = useState("");
  const onnxDownloadTimer = useRef<ReturnType<typeof setInterval> | null>(
    null,
  );

  // OCR
  const [ocrEnabled, setOcrEnabled] = useState(false);
  const [ocrBackend, setOcrBackend] = useState<"onnx" | "remote">("onnx");
  const [ocrModel, setOcrModel] = useState<string>();
  const [ocrProviderId, setOcrProviderId] = useState<string>();
  const [ocrRemoteProviders, setOcrRemoteProviders] = useState<
    RemoteProvider[]
  >([]);

  // Rerank
  const [rerankEnabled, setRerankEnabled] = useState(false);
  const [rerankProviderId, setRerankProviderId] = useState<string>();
  const [rerankModel, setRerankModel] = useState<string>();
  const [rerankProviders, setRerankProviders] = useState<
    KnowledgeRerankOptions["providers"]
  >([]);

  // Knowledge graph
  const [graphEnabled, setGraphEnabled] = useState(false);
  const [graphProviderId, setGraphProviderId] = useState<string>();
  const [graphModel, setGraphModel] = useState<string>();
  const [graphProviders, setGraphProviders] = useState<
    KnowledgeGraphOptions["remote"]
  >([]);

  // Advanced-retrieval small model
  const [pageindexProviderId, setPageindexProviderId] = useState<string>();
  const [pageindexModel, setPageindexModel] = useState<string>();

  const hydrate = useCallback((next: KnowledgeCapability) => {
    setCapability(next);
    setEnabled(Boolean(next.feature_enabled));
    setBackend(next.backend);
    setModel(next.selected_model || undefined);
    setProviderId(next.provider_id || undefined);
    setOcrEnabled(Boolean(next.ocr?.enabled));
    setOcrBackend(next.ocr?.backend ?? "onnx");
    setOcrModel(next.ocr?.model || "rapidocr");
    setOcrProviderId(next.ocr?.provider_id || undefined);
    setRerankEnabled(Boolean(next.rerank?.enabled));
    setRerankProviderId(next.rerank?.provider_id || undefined);
    setRerankModel(next.rerank?.model || undefined);
    setGraphEnabled(Boolean(next.graph?.enabled));
    setGraphProviderId(next.graph?.provider_id || undefined);
    setGraphModel(next.graph?.model || undefined);
    setPageindexProviderId(next.pageindex_llm?.provider_id || undefined);
    setPageindexModel(next.pageindex_llm?.model || undefined);
  }, []);

  const loadCapability = useCallback(async () => {
    try {
      hydrate(await knowledgeBasesApi.getCapability());
    } catch (error) {
      message.error(
        apiErrorMessage(error, t("knowledgeBases.loadFailed"), t),
      );
    }
  }, [hydrate, message, t]);

  const loadEmbeddingOptions = useCallback(
    async (allOnnx = false) => {
      if (allOnnx) setOnnxExpanding(true);
      else setOptionsLoading(true);
      try {
        const options = await knowledgeBasesApi.getEmbeddingOptions({
          allOnnx,
        });
        setCatalog(options.onnx);
        setRemoteProviders(options.remote);
        if (allOnnx) {
          onnxExpandedRef.current = true;
          setOnnxExpanded(true);
        }
        return options;
      } catch (error) {
        message.error(
          apiErrorMessage(error, t("knowledgeBases.loadFailed"), t),
        );
        return undefined;
      } finally {
        setOptionsLoading(false);
        setOnnxExpanding(false);
      }
    },
    [message, t],
  );

  const loadOtherOptions = useCallback(async () => {
    const [ocr, rerank, graph] = await Promise.all([
      knowledgeBasesApi.getOcrOptions().catch(() => undefined),
      knowledgeBasesApi.getRerankOptions().catch(() => undefined),
      knowledgeBasesApi.getGraphOptions().catch(() => undefined),
    ]);
    if (ocr) setOcrRemoteProviders(ocr.remote);
    if (rerank) setRerankProviders(rerank.providers);
    if (graph) setGraphProviders(graph.remote);
  }, []);

  const loadAll = useCallback(async () => {
    setLoading(true);
    try {
      await Promise.all([loadCapability(), loadOtherOptions()]);
      await loadEmbeddingOptions(false);
    } finally {
      setLoading(false);
    }
  }, [loadCapability, loadEmbeddingOptions, loadOtherOptions]);

  const stopOnnxDownloadWatch = useCallback(() => {
    if (onnxDownloadTimer.current) {
      clearInterval(onnxDownloadTimer.current);
      onnxDownloadTimer.current = null;
    }
  }, []);

  useEffect(() => () => stopOnnxDownloadWatch(), [stopOnnxDownloadWatch]);

  const applyOnnxDownloadProgress = useCallback(
    (modelId: string, status: string, progress: number) => {
      const pct = Math.max(0, Math.min(100, Math.round((progress || 0) * 100)));
      setDownloadProgress(pct);
      if (status === "loading") {
        setDownloadProgressLabel(
          t("models.onnxDownloadLoading", { model: modelId }),
        );
      } else if (status === "downloading") {
        setDownloadProgressLabel(
          t("models.onnxDownloading", { model: modelId }),
        );
      } else {
        setDownloadProgressLabel(t("models.localDownloadPreparing"));
      }
    },
    [t],
  );

  const finishOnnxDownload = useCallback(
    async (modelId: string, status: string, error?: string | null) => {
      stopOnnxDownloadWatch();
      setOnnxDownloading(false);
      setDownloadProgressOpen(false);
      await loadEmbeddingOptions(onnxExpandedRef.current);
      if (status === "done") {
        try {
          await knowledgeBasesApi.activateOnnx(modelId);
          message.success(t("knowledgeBases.onnxServiceEnabled"));
        } catch (activateError) {
          message.success(t("models.onnxDownloadDone", { model: modelId }));
          message.warning(
            apiErrorMessage(
              activateError,
              t("knowledgeBases.featureSaveFailed"),
              t,
            ),
          );
        }
        return;
      }
      message.error(error || t("models.onnxDownloadFailed"));
    },
    [loadEmbeddingOptions, message, stopOnnxDownloadWatch, t],
  );

  const watchOnnxDownloadStatus = useCallback(
    (modelId: string) => {
      stopOnnxDownloadWatch();
      let inFlight = false;
      let stopped = false;
      const tick = async () => {
        if (inFlight || stopped) return;
        inFlight = true;
        try {
          const state = await knowledgeBasesApi.getOnnxDownloadStatus();
          applyOnnxDownloadProgress(
            state.model_name || modelId,
            state.status,
            state.progress,
          );
          if (state.status === "done" || state.status === "failed") {
            stopped = true;
            stopOnnxDownloadWatch();
            await finishOnnxDownload(
              state.model_name || modelId,
              state.status,
              state.error,
            );
          }
        } catch (error) {
          stopped = true;
          stopOnnxDownloadWatch();
          await finishOnnxDownload(
            modelId,
            "failed",
            error instanceof Error ? error.message : String(error),
          );
        } finally {
          inFlight = false;
        }
      };
      onnxDownloadTimer.current = setInterval(() => {
        void tick();
      }, 500);
      void tick();
    },
    [applyOnnxDownloadProgress, finishOnnxDownload, stopOnnxDownloadWatch],
  );

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  // Resume a download that is already running on the server.
  useEffect(() => {
    void knowledgeBasesApi
      .getOnnxDownloadStatus()
      .then((state) => {
        if (state.status === "downloading" || state.status === "loading") {
          setOnnxDownloading(true);
          setDownloadProgressModel(state.model_name);
          setDownloadProgressOpen(true);
          applyOnnxDownloadProgress(
            state.model_name,
            state.status,
            state.progress,
          );
          watchOnnxDownloadStatus(state.model_name);
        }
      })
      .catch(() => undefined);
    // Runs once on mount; the watcher owns later updates.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // A probe describes one model; drop it as soon as the draft points elsewhere.
  useEffect(() => {
    setOnnxProbe(null);
  }, [model, backend]);

  const runOnnxProbe = async () => {
    if (!model) return;
    setOnnxProbing(true);
    try {
      setOnnxProbe(await knowledgeBasesApi.testOnnx(model));
    } catch (error) {
      setOnnxProbe({
        ok: false,
        error: error instanceof Error ? error.message : String(error),
      });
    } finally {
      setOnnxProbing(false);
    }
  };

  const startOnnxDownload = async (modelId: string) => {
    const selected = catalog.find((item) => item.id === modelId);
    const size = formatSizeGb(selected?.size_gb);
    modal.confirm({
      title: t("models.localDownloadConfirmTitle"),
      content: t("models.localDownloadConfirmOnnx", {
        name: modelId,
        size: size || t("knowledgeBases.sizeUnknown"),
      }),
      okText: t("knowledgeBases.downloadModel"),
      cancelText: t("common.cancel"),
      // Return void so antd closes this confirm immediately; an async onOk
      // would stay open until downloadOnnx settles.
      onOk: () => {
        setOnnxDownloading(true);
        setDownloadProgressModel(modelId);
        setDownloadProgress(0);
        setDownloadProgressLabel(t("models.localDownloadPreparing"));
        setDownloadProgressOpen(true);
        void knowledgeBasesApi.downloadOnnx(modelId).then(
          () => {
            watchOnnxDownloadStatus(modelId);
          },
          (error: unknown) => {
            setOnnxDownloading(false);
            setDownloadProgressOpen(false);
            message.error(
              apiErrorMessage(error, t("models.onnxDownloadFailed"), t),
            );
          },
        );
      },
    });
  };

  const dismissDownloadProgressToBackground = () => {
    setDownloadProgressOpen(false);
    message.info(t("models.localDownloadBackground"));
  };

  const save = async (confirmed = false) => {
    if (!enabled) {
      setSaving(true);
      try {
        hydrate(await knowledgeBasesApi.setFeature({ enabled: false }));
        message.success(t("knowledgeBases.featureDisabled"));
      } catch (error) {
        message.error(
          apiErrorMessage(error, t("knowledgeBases.featureSaveFailed"), t),
        );
      } finally {
        setSaving(false);
      }
      return;
    }
    if (!model || (backend === "remote" && !providerId)) return;
    if (ocrEnabled && ocrBackend === "remote" && (!ocrProviderId || !ocrModel)) {
      return;
    }
    if (rerankEnabled && (!rerankProviderId || !rerankModel)) return;
    if (graphEnabled && (!graphProviderId || !graphModel)) return;
    if (pageindexProviderId && !pageindexModel) return;
    if (
      backend === "onnx" &&
      !catalog.find((item) => item.id === model)?.downloaded
    ) {
      message.warning(t("knowledgeBases.downloadNeedModel"));
      return;
    }
    if (
      !confirmed &&
      capability?.feature_enabled &&
      (capability.backend !== backend ||
        capability.selected_model !== model ||
        capability.provider_id !== (backend === "remote" ? providerId : "") ||
        capability.ocr?.enabled !== ocrEnabled ||
        capability.ocr?.backend !== ocrBackend ||
        (ocrEnabled &&
          ocrBackend === "remote" &&
          (capability.ocr?.model !== ocrModel ||
            capability.ocr?.provider_id !== ocrProviderId)))
    ) {
      modal.confirm({
        title: t("knowledgeBases.rebuildConfirmTitle"),
        content: t("knowledgeBases.rebuildConfirmDescription"),
        okText: t("common.confirm"),
        cancelText: t("common.cancel"),
        onOk: () => void save(true),
      });
      return;
    }
    setSaving(true);
    try {
      hydrate(
        await knowledgeBasesApi.setFeature({
          enabled: true,
          backend,
          model,
          provider_id: backend === "remote" ? providerId : "",
          ocr_enabled: ocrEnabled,
          ocr_backend: ocrBackend,
          ocr_model: ocrBackend === "remote" ? ocrModel : "rapidocr",
          ocr_provider_id: ocrBackend === "remote" ? ocrProviderId : "",
          rerank_enabled: rerankEnabled,
          rerank_provider_id: rerankProviderId ?? "",
          rerank_model: rerankModel ?? "",
          graph_enabled: graphEnabled,
          graph_provider_id: graphProviderId ?? "",
          graph_model: graphModel ?? "",
          pageindex_llm_provider_id: pageindexProviderId ?? "",
          pageindex_llm_model: pageindexModel ?? "",
        }),
      );
      message.success(t("knowledgeBases.featureEnabled"));
    } catch (error) {
      message.error(
        apiErrorMessage(error, t("knowledgeBases.featureSaveFailed"), t),
      );
    } finally {
      setSaving(false);
    }
  };

  const saveDisabled = enabled
    ? !model ||
      (backend === "remote" && !providerId) ||
      (ocrEnabled && ocrBackend === "remote" && (!ocrProviderId || !ocrModel)) ||
      (rerankEnabled && (!rerankProviderId || !rerankModel)) ||
      (graphEnabled && (!graphProviderId || !graphModel)) ||
      (backend === "onnx" &&
        !catalog.find((item) => item.id === model)?.downloaded) ||
      optionsLoading ||
      onnxDownloading
    : false;

  if (loading) {
    return (
      <div className={styles.panel}>
        <Card>
          <Spin />
        </Card>
      </div>
    );
  }

  return (
    <div className={styles.panel}>
      <Card className={styles.headerCard}>
        <div className={styles.headerRow}>
          <div className={styles.headerCopy}>
            <h2 className={styles.headerTitle}>
              {t("knowledgeBases.settingsTitle")}
            </h2>
            <p className={styles.headerLead}>
              {t("knowledgeBases.settingsLead")}
            </p>
            <p className={styles.scopeHint}>{t("models.knowledgeScopeHint")}</p>
          </div>
          <div className={styles.headerActions}>
            <label className={styles.enableToggle}>
              <Switch
                size="small"
                checked={enabled}
                onChange={setEnabled}
                aria-label={t("knowledgeBases.settingsOpen")}
              />
              <span>{t("knowledgeBases.settingsOpen")}</span>
            </label>
            <Button
              icon={<RefreshCw size={14} />}
              onClick={() => void loadAll()}
              loading={optionsLoading}
            >
              {t("common.refresh")}
            </Button>
            <Button
              type="primary"
              loading={saving}
              disabled={saveDisabled}
              onClick={() => void save()}
            >
              {t("common.save")}
            </Button>
          </div>
        </div>
      </Card>

      {enabled ? (
        <Spin spinning={optionsLoading}>
          <div className={styles.sections}>
            <Card
              className={styles.sectionCard}
              title={t("knowledgeBases.selectModel")}
            >
              <Radio.Group
                className={kbStyles.featureBackend}
                value={backend}
                onChange={(event) => {
                  setBackend(event.target.value);
                  setModel(undefined);
                }}
              >
                <Radio value="onnx">{t("knowledgeBases.localOnnx")}</Radio>
                <Radio value="remote">
                  {t("knowledgeBases.remoteEmbedding")}
                </Radio>
              </Radio.Group>
              {backend === "remote" ? (
                <div className={kbStyles.featureFields}>
                  <Select
                    value={providerId}
                    onChange={(id) => {
                      setProviderId(id);
                      setModel(undefined);
                    }}
                    placeholder={t("knowledgeBases.selectProvider")}
                    options={remoteProviders.map((provider) => ({
                      value: provider.provider_id,
                      label: provider.provider_name,
                    }))}
                    notFoundContent={t("knowledgeBases.noProviders")}
                  />
                  <div className={kbStyles.onnxModelList}>
                    {(
                      remoteProviders.find(
                        (provider) => provider.provider_id === providerId,
                      )?.models ?? []
                    ).map((item) => (
                      <button
                        key={item.id}
                        type="button"
                        className={cx(
                          kbStyles.onnxModelItem,
                          model === item.id && kbStyles.onnxModelItemActive,
                        )}
                        aria-pressed={model === item.id}
                        onClick={() => setModel(item.id)}
                      >
                        <span className={kbStyles.onnxModelName}>
                          {item.name}
                        </span>
                      </button>
                    ))}
                    {providerId &&
                    (remoteProviders.find(
                      (provider) => provider.provider_id === providerId,
                    )?.models.length ?? 0) === 0 ? (
                      <span className={kbStyles.settingsHint}>
                        {t("knowledgeBases.noModels")}
                      </span>
                    ) : null}
                  </div>
                </div>
              ) : (
                <div className={kbStyles.onnxModelList}>
                  {catalog.map((item) => {
                    const selected = model === item.id;
                    const size = formatSizeGb(item.size_gb);
                    const downloading =
                      onnxDownloading && downloadProgressModel === item.id;
                    return (
                      <div
                        key={item.id}
                        className={cx(
                          kbStyles.onnxModelItem,
                          selected && kbStyles.onnxModelItemActive,
                        )}
                        onClick={() => setModel(item.id)}
                        onKeyDown={(event) => {
                          if (event.key === "Enter" || event.key === " ") {
                            event.preventDefault();
                            setModel(item.id);
                          }
                        }}
                        role="button"
                        tabIndex={0}
                      >
                        <div className={kbStyles.onnxModelInfo}>
                          <span className={kbStyles.onnxModelName}>
                            {item.name}
                          </span>
                          <span className={kbStyles.onnxModelMeta}>
                            {item.recommended
                              ? t("knowledgeBases.recommended")
                              : null}
                            {item.recommended ? " · " : null}
                            {size
                              ? t("knowledgeBases.approxSize", { size })
                              : t("knowledgeBases.sizeUnknown")}
                            {item.downloaded
                              ? null
                              : ` · ${t("knowledgeBases.notDownloaded")}`}
                          </span>
                        </div>
                        {item.downloaded ? null : (
                          <Button
                            size="small"
                            icon={<Download size={14} />}
                            loading={downloading}
                            disabled={onnxDownloading && !downloading}
                            onClick={(event) => {
                              event.stopPropagation();
                              setModel(item.id);
                              void startOnnxDownload(item.id);
                            }}
                          >
                            {t("knowledgeBases.downloadModel")}
                          </Button>
                        )}
                      </div>
                    );
                  })}
                  {catalog.length === 0 ? (
                    <span className={kbStyles.settingsHint}>
                      {t("knowledgeBases.noModels")}
                    </span>
                  ) : null}
                  {catalog.length > 0 && !onnxExpanded ? (
                    <Button
                      type="link"
                      loading={onnxExpanding}
                      className={kbStyles.showMoreOnnx}
                      onClick={() => void loadEmbeddingOptions(true)}
                    >
                      {t("knowledgeBases.showMoreOnnx")}
                    </Button>
                  ) : null}
                </div>
              )}
              {backend === "onnx" && model ? (
                <div className={kbStyles.onnxReadiness}>
                  <ReadinessRow
                    label={t("knowledgeBases.checkRuntime")}
                    ok={Boolean(capability?.checks.deps_available)}
                    okText={t("knowledgeBases.checkInstalled")}
                    failText={t("knowledgeBases.checkRuntimeMissing")}
                  />
                  <ReadinessRow
                    label={t("knowledgeBases.checkWeights")}
                    ok={Boolean(
                      catalog.find((item) => item.id === model)?.downloaded,
                    )}
                    okText={t("knowledgeBases.checkDownloaded")}
                    failText={t("knowledgeBases.notDownloaded")}
                  />
                  <div className={kbStyles.onnxReadinessRow}>
                    <span className={kbStyles.onnxReadinessLabel}>
                      {t("knowledgeBases.checkEncode")}
                    </span>
                    {onnxProbe ? (
                      <Typography.Text
                        type={onnxProbe.ok ? "success" : "danger"}
                      >
                        {onnxProbe.ok
                          ? t("knowledgeBases.probeOk", {
                              dim: onnxProbe.dim ?? "?",
                              ms: Math.round(onnxProbe.latency_ms ?? 0),
                            })
                          : (onnxProbe.error ?? t("knowledgeBases.probeFailed"))}
                      </Typography.Text>
                    ) : (
                      <Typography.Text type="secondary">
                        {t("knowledgeBases.probeIdle")}
                      </Typography.Text>
                    )}
                    <Button
                      type="link"
                      size="small"
                      loading={onnxProbing}
                      onClick={() => void runOnnxProbe()}
                    >
                      {t("knowledgeBases.probeRun")}
                    </Button>
                  </div>
                </div>
              ) : null}
              <span className={kbStyles.settingsHint}>
                {t("knowledgeBases.enableDescription")}
              </span>
              <Typography.Link
                onClick={() => navigate("/admin/models?tab=embedding")}
              >
                {t("knowledgeBases.manageModels")}
              </Typography.Link>
            </Card>

            <Card className={styles.sectionCard}>
              <div className={kbStyles.formOptions}>
                <div className={kbStyles.formOptionRow}>
                  <div className={kbStyles.formOptionCopy}>
                    <span className={kbStyles.switchLabel}>
                      {t("knowledgeBases.ocrTitle")}
                    </span>
                    <span className={kbStyles.formOptionHint}>
                      {t("knowledgeBases.ocrDescription")}
                    </span>
                  </div>
                  <Switch
                    size="small"
                    checked={ocrEnabled}
                    onChange={setOcrEnabled}
                  />
                </div>
              </div>
              {ocrEnabled ? (
                <div className={kbStyles.featureFields}>
                  <Radio.Group
                    className={kbStyles.featureBackend}
                    value={ocrBackend}
                    onChange={(event) => {
                      const next = event.target.value as "onnx" | "remote";
                      setOcrBackend(next);
                      setOcrModel(next === "onnx" ? "rapidocr" : undefined);
                      setOcrProviderId(undefined);
                    }}
                  >
                    <Radio value="onnx">{t("knowledgeBases.ocrLocal")}</Radio>
                    <Radio value="remote">
                      {t("knowledgeBases.ocrRemote")}
                    </Radio>
                  </Radio.Group>
                  {ocrBackend === "onnx" ? (
                    <div
                      className={cx(
                        kbStyles.onnxModelItem,
                        kbStyles.onnxModelItemActive,
                      )}
                    >
                      <div className={kbStyles.onnxModelInfo}>
                        <span className={kbStyles.onnxModelName}>
                          RapidOCR (ONNX)
                        </span>
                        <span className={kbStyles.onnxModelMeta}>
                          {t("knowledgeBases.ocrLocalHint")}
                        </span>
                      </div>
                    </div>
                  ) : (
                    <>
                      <Alert
                        type="warning"
                        showIcon
                        message={t("knowledgeBases.ocrRemotePrivacy")}
                      />
                      <Select
                        value={ocrProviderId}
                        onChange={(id) => {
                          setOcrProviderId(id);
                          setOcrModel(undefined);
                        }}
                        placeholder={t("knowledgeBases.selectProvider")}
                        options={ocrRemoteProviders.map((provider) => ({
                          value: provider.provider_id,
                          label: provider.provider_name,
                        }))}
                        notFoundContent={t("knowledgeBases.ocrNoProviders")}
                      />
                      <Select
                        value={ocrModel}
                        onChange={setOcrModel}
                        placeholder={t("knowledgeBases.ocrSelectModel")}
                        options={(
                          ocrRemoteProviders.find(
                            (provider) =>
                              provider.provider_id === ocrProviderId,
                          )?.models ?? []
                        ).map((item) => ({ value: item.id, label: item.name }))}
                        disabled={!ocrProviderId}
                        notFoundContent={t("knowledgeBases.ocrNoModels")}
                      />
                    </>
                  )}
                </div>
              ) : null}
            </Card>

            <Card className={styles.sectionCard}>
              <div className={kbStyles.formOptions}>
                <div className={kbStyles.formOptionRow}>
                  <div className={kbStyles.formOptionCopy}>
                    <span className={kbStyles.switchLabel}>
                      {t("knowledgeBases.rerankTitle")}
                    </span>
                    <span className={kbStyles.formOptionHint}>
                      {t("knowledgeBases.rerankDescription")}
                    </span>
                  </div>
                  <Switch
                    size="small"
                    checked={rerankEnabled}
                    onChange={setRerankEnabled}
                  />
                </div>
              </div>
              {rerankEnabled ? (
                <div className={kbStyles.featureFields}>
                  <Select
                    value={rerankProviderId}
                    onChange={(id) => {
                      setRerankProviderId(id);
                      setRerankModel(undefined);
                    }}
                    placeholder={t("knowledgeBases.selectProvider")}
                    options={rerankProviders.map((provider) => ({
                      value: provider.provider_id,
                      label: provider.provider_name,
                    }))}
                    notFoundContent={t("knowledgeBases.rerankNoProviders")}
                  />
                  <Select
                    value={rerankModel}
                    onChange={setRerankModel}
                    placeholder={t("knowledgeBases.rerankSelectModel")}
                    options={(
                      rerankProviders.find(
                        (provider) =>
                          provider.provider_id === rerankProviderId,
                      )?.models ?? []
                    ).map((item) => ({ value: item.id, label: item.name }))}
                    disabled={!rerankProviderId}
                  />
                  <span className={kbStyles.formOptionHint}>
                    {t("knowledgeBases.rerankFallbackHint")}
                  </span>
                </div>
              ) : null}
            </Card>

            <Card className={styles.sectionCard}>
              <div className={kbStyles.formOptions}>
                <div className={kbStyles.formOptionRow}>
                  <div className={kbStyles.formOptionCopy}>
                    <span className={kbStyles.switchLabel}>
                      {t("knowledgeBases.graphSettingsTitle")}
                    </span>
                    <span className={kbStyles.formOptionHint}>
                      {t("knowledgeBases.graphSettingsDescription")}
                    </span>
                  </div>
                  <Switch
                    size="small"
                    checked={graphEnabled}
                    onChange={setGraphEnabled}
                  />
                </div>
              </div>
              {graphEnabled ? (
                <div className={kbStyles.featureFields}>
                  <div className={kbStyles.settingsFieldLabel}>
                    {t("knowledgeBases.graphModelLabel")}
                  </div>
                  <Select
                    value={graphProviderId}
                    onChange={(id) => {
                      setGraphProviderId(id);
                      setGraphModel(undefined);
                    }}
                    placeholder={t("knowledgeBases.selectProvider")}
                    options={graphProviders.map((provider) => ({
                      value: provider.provider_id,
                      label: provider.provider_name,
                    }))}
                    notFoundContent={t("knowledgeBases.graphNoProviders")}
                  />
                  <div className={kbStyles.onnxModelList}>
                    {(
                      graphProviders.find(
                        (provider) => provider.provider_id === graphProviderId,
                      )?.models ?? []
                    ).map((item) => (
                      <button
                        key={item.id}
                        type="button"
                        className={cx(
                          kbStyles.onnxModelItem,
                          graphModel === item.id &&
                            kbStyles.onnxModelItemActive,
                        )}
                        aria-pressed={graphModel === item.id}
                        onClick={() => setGraphModel(item.id)}
                      >
                        <span className={kbStyles.onnxModelName}>
                          {item.name}
                        </span>
                      </button>
                    ))}
                    {graphProviderId &&
                    (graphProviders.find(
                      (provider) => provider.provider_id === graphProviderId,
                    )?.models.length ?? 0) === 0 ? (
                      <span className={kbStyles.settingsHint}>
                        {t("knowledgeBases.graphNoModels")}
                      </span>
                    ) : null}
                  </div>
                  <Alert
                    type="warning"
                    showIcon
                    message={t("knowledgeBases.graphSettingsPrivacy")}
                  />
                </div>
              ) : null}
            </Card>

            <Card className={styles.sectionCard}>
              <div className={kbStyles.formOptions}>
                <div className={kbStyles.formOptionRow}>
                  <div className={kbStyles.formOptionCopy}>
                    <span className={kbStyles.switchLabel}>
                      {t("knowledgeBases.advancedRetrievalTitle")}
                    </span>
                    <span className={kbStyles.formOptionHint}>
                      {t("knowledgeBases.advancedRetrievalDescription")}
                    </span>
                  </div>
                </div>
              </div>
              <div className={kbStyles.featureFields}>
                <div className={kbStyles.settingsFieldLabel}>
                  {t("knowledgeBases.advancedRetrievalModelLabel")}
                </div>
                <Select
                  value={pageindexProviderId}
                  onChange={(id) => {
                    setPageindexProviderId(id);
                    setPageindexModel(undefined);
                  }}
                  placeholder={t("knowledgeBases.selectProvider")}
                  options={graphProviders.map((provider) => ({
                    value: provider.provider_id,
                    label: provider.provider_name,
                  }))}
                  notFoundContent={t("knowledgeBases.graphNoProviders")}
                  allowClear
                />
                <div className={kbStyles.onnxModelList}>
                  {(
                    graphProviders.find(
                      (provider) =>
                        provider.provider_id === pageindexProviderId,
                    )?.models ?? []
                  ).map((item) => (
                    <button
                      key={item.id}
                      type="button"
                      className={cx(
                        kbStyles.onnxModelItem,
                        pageindexModel === item.id &&
                          kbStyles.onnxModelItemActive,
                      )}
                      aria-pressed={pageindexModel === item.id}
                      onClick={() => setPageindexModel(item.id)}
                    >
                      <span className={kbStyles.onnxModelName}>
                        {item.name}
                      </span>
                    </button>
                  ))}
                </div>
                <span className={kbStyles.formOptionHint}>
                  {t("knowledgeBases.advancedRetrievalFallbackHint")}
                </span>
              </div>
            </Card>
          </div>
        </Spin>
      ) : null}

      <Modal
        open={downloadProgressOpen}
        title={t("models.localDownloadProgressTitle")}
        onCancel={dismissDownloadProgressToBackground}
        closable
        maskClosable
        destroyOnHidden={false}
        zIndex={2100}
        footer={
          <Button onClick={dismissDownloadProgressToBackground}>
            {t("models.localDownloadContinueBackground")}
          </Button>
        }
      >
        <div className={kbStyles.downloadProgressLabel}>
          {downloadProgressLabel || downloadProgressModel}
        </div>
        <Progress percent={downloadProgress} status="active" />
        <span className={kbStyles.settingsHint}>
          {t("models.localDownloadBackgroundHint")}
        </span>
      </Modal>
    </div>
  );
}

export default KnowledgeSettingsPanel;
