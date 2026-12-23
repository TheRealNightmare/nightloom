/** The few WebExtension APIs the popup uses (Chrome and Firefox both offer `chrome.*`). */
declare namespace chrome {
  namespace storage {
    const local: {
      get(keys: string[]): Promise<Record<string, unknown>>;
      set(items: Record<string, unknown>): Promise<void>;
      remove(keys: string[]): Promise<void>;
    };
  }
  namespace tabs {
    interface Tab {
      id?: number;
      windowId: number;
      url?: string;
      title?: string;
    }
    function query(query: { active: boolean; currentWindow: boolean }): Promise<Tab[]>;
    function captureVisibleTab(windowId: number, options: { format: "png" }): Promise<string>;
    function create(properties: { url: string }): Promise<Tab>;
  }
  namespace scripting {
    function executeScript<T>(injection: {
      target: { tabId: number };
      func: () => T;
    }): Promise<{ result?: T }[]>;
  }
  namespace permissions {
    function request(permissions: { origins: string[] }): Promise<boolean>;
  }
}
