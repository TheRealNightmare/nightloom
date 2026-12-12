import { useEffect, useId, useState, type SubmitEvent } from "react";

import {
  addAiProvider,
  changeAiProvider,
  getAiPresets,
  listAiProviders,
  MAX_AI_PROVIDERS,
  removeAiProvider,
  testAiProvider,
  type AiPresets,
  type AiProvider,
  type AiProviderChange,
} from "../api/ai";
import { RequestAbortedError } from "../api/client";
import { useDocumentTitle } from "../app/documentTitle";
import { describeCaseError } from "../cases/errors";
import { LoadError, Loading } from "../cases/Feedback";
import { AiUsage } from "./AiUsage";
import { Modal } from "../components/Modal";
import {
  AI_NOT_SET_UP,
  AI_PAGE_INTRO,
  AI_PRIVACY_NOTE,
  hostOf,
  STATUS_LABELS,
  testText,
} from "./aiText";

/** How often the list is read again while a test runs. */
const POLL_MS = 2000;

/**
 * /account/ai: the signed-in user's own AI providers. Add one (provider, key,
 * then it is tested at once), pick its model, make it the default, replace
 * its key, remove it. Keys go in and never come out.
 */
export function AiProvidersPage() {
  useDocumentTitle("AI providers");
  const [presets, setPresets] = useState<AiPresets | null>(null);
  const [providers, setProviders] = useState<AiProvider[] | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);
  const [busy, setBusy] = useState<string | null>(null);
  const [removing, setRemoving] = useState<AiProvider | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    Promise.all([
      getAiPresets({ signal: controller.signal }),
      listAiProviders({ signal: controller.signal }),
    ]).then(
      ([loadedPresets, loaded]) => {
        setPresets(loadedPresets);
        setProviders(loaded);
        setLoadError(null);
      },
      (caught: unknown) => {
        if (!(caught instanceof RequestAbortedError)) setLoadError(describeCaseError(caught));
      },
    );
    return () => {
      controller.abort();
    };
  }, [attempt]);

  // While a test runs, read the list again until it ends.
  const testing = providers?.some((provider) => provider.test_status === "testing") ?? false;
  useEffect(() => {
    if (!testing) return undefined;
    const controller = new AbortController();
    const timer = window.setInterval(() => {
      listAiProviders({ signal: controller.signal }).then(setProviders, () => {
        // The next tick tries again.
      });
    }, POLL_MS);
    return () => {
      window.clearInterval(timer);
      controller.abort();
    };
  }, [testing]);

  const replace = (next: AiProvider) => {
    setProviders((current) => {
      if (current === null) return [next];
      const list = current.map((item) =>
        item.id === next.id
          ? next
          : next.is_default && item.is_default
            ? { ...item, is_default: false }
            : item,
      );
      return list.some((item) => item.id === next.id) ? list : [...list, next];
    });
  };

  const act = async (id: string, action: () => Promise<AiProvider | null>) => {
    setBusy(id);
    setError(null);
    try {
      const next = await action();
      if (next !== null) replace(next);
    } catch (caught) {
      setError(describeCaseError(caught));
    } finally {
      setBusy(null);
    }
  };

  const change = (provider: AiProvider, body: AiProviderChange) =>
    act(provider.id, () => changeAiProvider(provider.id, body));
  const test = (provider: AiProvider) => act(provider.id, () => testAiProvider(provider.id));

  const remove = async (provider: AiProvider) => {
    setRemoving(null);
    setBusy(provider.id);
    setError(null);
    try {
      await removeAiProvider(provider.id);
      // The default may have moved: read the list again.
      setProviders(await listAiProviders());
    } catch (caught) {
      setError(describeCaseError(caught));
    } finally {
      setBusy(null);
    }
  };

  const items = providers ?? [];

  return (
    <main className="page page--narrow">
      <div className="page__header">
        <h1 className="page__title">AI providers</h1>
      </div>
      <p className="section__hint">{AI_PAGE_INTRO}</p>
      <p className="section__hint">{AI_PRIVACY_NOTE}</p>
      {providers === null && loadError !== null ? (
        <LoadError
          message={loadError}
          onRetry={() => {
            setLoadError(null);
            setAttempt((n) => n + 1);
          }}
        />
      ) : (
        error !== null && (
          <p className="form-error" role="alert">
            {error}
          </p>
        )
      )}
      {providers === null && loadError === null && <Loading label="Loading your AI providers…" />}
      {presets !== null && !presets.enabled && (
        <p className="ai-notice" role="status">
          {AI_NOT_SET_UP}
        </p>
      )}
      {items.length > 0 && (
        <ul className="ai-providers" aria-label="Your AI providers">
          {items.map((provider) => (
            <ProviderCard
              key={provider.id}
              provider={provider}
              busy={busy === provider.id}
              onChange={(body) => change(provider, body)}
              onTest={() => test(provider)}
              onRemove={() => {
                setRemoving(provider);
              }}
            />
          ))}
        </ul>
      )}
      {items.length > 0 && <AiUsage />}
      {presets !== null && providers !== null && presets.enabled && (
        <AddProvider
          presets={presets}
          full={items.length >= MAX_AI_PROVIDERS}
          first={items.length === 0}
          onAdded={async (added) => {
            replace(added);
            // Test it straight away: one step fewer, and the models arrive.
            await test(added);
          }}
        />
      )}
      {removing !== null && (
        <Modal
          title={`Remove ${removing.label}?`}
          description="Its key is deleted. AI features you start will use your default provider instead."
          onClose={() => {
            setRemoving(null);
          }}
        >
          <div className="button-row">
            <button
              type="button"
              className="button"
              onClick={() => {
                setRemoving(null);
              }}
            >
              Keep it
            </button>
            <button
              type="button"
              className="button button--danger"
              onClick={() => {
                void remove(removing);
              }}
            >
              Remove
            </button>
          </div>
        </Modal>
      )}
    </main>
  );
}

interface ProviderCardProps {
  provider: AiProvider;
  busy: boolean;
  onChange: (body: AiProviderChange) => Promise<void>;
  onTest: () => Promise<void>;
  onRemove: () => void;
}

function ProviderCard({ provider, busy, onChange, onTest, onRemove }: ProviderCardProps) {
  const id = useId();
  const [model, setModel] = useState(provider.model ?? "");
  const [savedModel, setSavedModel] = useState(provider.model);
  // The model saved elsewhere (or reset) wins over an untouched field.
  if (savedModel !== provider.model) {
    setSavedModel(provider.model);
    setModel(provider.model ?? "");
  }
  const [newKey, setNewKey] = useState<string | null>(null);
  const testing = provider.test_status === "testing";

  return (
    <li className="ai-provider" aria-label={provider.label}>
      <div className="ai-provider__head">
        <h2 className="ai-provider__name">{provider.label}</h2>
        {provider.is_default && <span className="ai-provider__badge">Default</span>}
        <span className="ai-provider__status" data-status={provider.test_status}>
          {STATUS_LABELS[provider.test_status]}
        </span>
      </div>
      <p className="ai-provider__meta">
        {provider.preset_title} · {hostOf(provider.base_url)}
        {provider.local ? " · on your network" : ""}
        {provider.key_hint !== null && (
          <>
            {" "}
            · key <code>{provider.key_hint}</code>
          </>
        )}
      </p>
      <p className="ai-provider__test" data-status={provider.test_status} role="status">
        {testText(provider)}
      </p>
      <form
        className="ai-provider__model"
        onSubmit={(event: SubmitEvent<HTMLFormElement>) => {
          event.preventDefault();
          void onChange({ model: model.trim() });
        }}
      >
        <label className="field__label" htmlFor={`${id}-model`}>
          Model
        </label>
        <div className="ai-provider__row">
          <input
            id={`${id}-model`}
            className="field__input"
            list={`${id}-models`}
            value={model}
            placeholder={provider.models.length > 0 ? "Choose or type a model" : "Model ID"}
            autoComplete="off"
            spellCheck={false}
            onChange={(event) => {
              setModel(event.target.value);
            }}
          />
          <datalist id={`${id}-models`}>
            {provider.models.map((name) => (
              <option key={name} value={name} />
            ))}
          </datalist>
          <button
            type="submit"
            className="button"
            disabled={busy || model.trim() === "" || model.trim() === (provider.model ?? "")}
          >
            Save model
          </button>
        </div>
      </form>
      {newKey !== null && (
        <form
          className="ai-provider__row"
          onSubmit={(event: SubmitEvent<HTMLFormElement>) => {
            event.preventDefault();
            void onChange({ api_key: newKey }).then(() => {
              setNewKey(null);
            });
          }}
        >
          <label className="visually-hidden" htmlFor={`${id}-key`}>
            New API key for {provider.label}
          </label>
          <input
            id={`${id}-key`}
            className="field__input"
            type="password"
            autoComplete="off"
            value={newKey}
            placeholder="New API key"
            onChange={(event) => {
              setNewKey(event.target.value);
            }}
          />
          <button type="submit" className="button" disabled={busy || newKey.trim() === ""}>
            Save key
          </button>
          <button
            type="button"
            className="button button--ghost"
            onClick={() => {
              setNewKey(null);
            }}
          >
            Cancel
          </button>
        </form>
      )}
      <div className="button-row">
        <button
          type="button"
          className="button button--primary"
          disabled={busy || testing}
          onClick={() => {
            void onTest();
          }}
        >
          {testing ? "Testing…" : provider.test_status === "untested" ? "Test" : "Test again"}
        </button>
        {!provider.is_default && (
          <button
            type="button"
            className="button"
            disabled={busy}
            onClick={() => {
              void onChange({ is_default: true });
            }}
          >
            Make default
          </button>
        )}
        {provider.key_hint !== null && newKey === null && (
          <button
            type="button"
            className="button"
            disabled={busy}
            onClick={() => {
              setNewKey("");
            }}
          >
            Replace key
          </button>
        )}
        <button
          type="button"
          className="button button--ghost"
          aria-label={`Remove ${provider.label}`}
          disabled={busy}
          onClick={onRemove}
        >
          Remove
        </button>
      </div>
    </li>
  );
}

interface AddProviderProps {
  presets: AiPresets;
  full: boolean;
  first: boolean;
  onAdded: (provider: AiProvider) => Promise<void>;
}

function AddProvider({ presets, full, first, onAdded }: AddProviderProps) {
  const id = useId();
  const [slug, setSlug] = useState(presets.items[0]?.slug ?? "");
  const [label, setLabel] = useState("");
  const [baseUrl, setBaseUrl] = useState("");
  const [key, setKey] = useState("");
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const preset = presets.items.find((item) => item.slug === slug);
  const local = slug === "local";
  const custom = slug === "custom";
  const localUrl = baseUrl === "" ? (presets.local_urls[0] ?? "") : baseUrl;
  const blocked = local && presets.local_urls.length === 0;

  const submit = async () => {
    if (preset === undefined || pending) return;
    if (preset.needs_key && key.trim() === "") {
      setError(`${preset.title} needs an API key.`);
      return;
    }
    setPending(true);
    setError(null);
    try {
      const added = await addAiProvider({
        preset: slug,
        ...(label.trim() !== "" ? { label: label.trim() } : {}),
        ...(local ? { base_url: localUrl } : custom ? { base_url: baseUrl.trim() } : {}),
        ...(key.trim() !== "" ? { api_key: key.trim() } : {}),
      });
      setLabel("");
      setBaseUrl("");
      setKey("");
      await onAdded(added);
    } catch (caught) {
      setError(describeCaseError(caught));
    } finally {
      setPending(false);
    }
  };

  return (
    <section className="section" aria-labelledby={`${id}-title`}>
      <h2 id={`${id}-title`} className="section__title">
        {first ? "Add your first provider" : "Add a provider"}
      </h2>
      {full ? (
        <p className="section__hint">
          You have {MAX_AI_PROVIDERS} providers, the most one person can keep. Remove one to add
          another.
        </p>
      ) : (
        <form
          noValidate
          className="ai-add"
          aria-label="Add an AI provider"
          onSubmit={(event: SubmitEvent<HTMLFormElement>) => {
            event.preventDefault();
            void submit();
          }}
        >
          <div className="field">
            <label className="field__label" htmlFor={`${id}-preset`}>
              Provider
            </label>
            <select
              id={`${id}-preset`}
              className="field__input"
              value={slug}
              onChange={(event) => {
                setSlug(event.target.value);
                setBaseUrl("");
                setError(null);
              }}
            >
              {presets.items.map((item) => (
                <option key={item.slug} value={item.slug}>
                  {item.title}
                </option>
              ))}
            </select>
          </div>
          {custom && (
            <div className="field">
              <label className="field__label" htmlFor={`${id}-url`}>
                Base URL
              </label>
              <input
                id={`${id}-url`}
                className="field__input"
                value={baseUrl}
                placeholder="https://api.example.com/v1"
                autoComplete="off"
                spellCheck={false}
                aria-describedby={`${id}-url-hint`}
                onChange={(event) => {
                  setBaseUrl(event.target.value);
                }}
              />
              <p id={`${id}-url-hint`} className="field__hint">
                Any OpenAI-compatible API on a public https:// address.
              </p>
            </div>
          )}
          {local &&
            (blocked ? (
              <p className="field__hint">
                Your administrator has not set up a model server on this network yet
                (NIGHTLOOM_AI_LOCAL_URLS).
              </p>
            ) : (
              <div className="field">
                <label className="field__label" htmlFor={`${id}-local`}>
                  Model server
                </label>
                <select
                  id={`${id}-local`}
                  className="field__input"
                  value={localUrl}
                  onChange={(event) => {
                    setBaseUrl(event.target.value);
                  }}
                >
                  {presets.local_urls.map((url) => (
                    <option key={url} value={url}>
                      {url}
                    </option>
                  ))}
                </select>
              </div>
            ))}
          {!local && (
            <div className="field">
              <label className="field__label" htmlFor={`${id}-key`}>
                API key
              </label>
              <input
                id={`${id}-key`}
                className="field__input"
                type="password"
                autoComplete="off"
                value={key}
                aria-describedby={`${id}-key-hint`}
                onChange={(event) => {
                  setKey(event.target.value);
                }}
              />
              <p id={`${id}-key-hint`} className="field__hint">
                Saved encrypted; after that only its last characters are shown.
                {preset?.key_help != null && (
                  <>
                    {" "}
                    <a href={preset.key_help} target="_blank" rel="noreferrer noopener">
                      Get an API key from {preset.title}
                    </a>
                  </>
                )}
              </p>
            </div>
          )}
          <div className="field">
            <label className="field__label" htmlFor={`${id}-label`}>
              Name (optional)
            </label>
            <input
              id={`${id}-label`}
              className="field__input"
              value={label}
              maxLength={80}
              placeholder={preset?.title ?? ""}
              onChange={(event) => {
                setLabel(event.target.value);
              }}
            />
          </div>
          {error !== null && (
            <p className="form-error" role="alert">
              {error}
            </p>
          )}
          <div className="button-row">
            <button type="submit" className="button button--primary" disabled={pending || blocked}>
              {pending ? "Adding…" : "Add and test"}
            </button>
          </div>
        </form>
      )}
    </section>
  );
}
