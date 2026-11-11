import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react";

export type Experience = "beginner" | "standard" | "professional";
export const EXPERIENCE_STORAGE_KEY = "ni-experience";
export const EXPERIENCE_OPTIONS: ReadonlyArray<{
  value: Experience;
  label: string;
  description: string;
}> = [
  {
    value: "beginner",
    label: "かんたん",
    description: "ニュースを読むことから始める。手順と用語の説明を表示します。",
  },
  {
    value: "standard",
    label: "標準",
    description: "現在の画面構成。ニュース・分析・検証をバランスよく表示します。",
  },
  {
    value: "professional",
    label: "プロ",
    description: "調査と検証をすばやく進める。表示を引き締め、出典と時点を併記します。",
  },
];

function isExperience(value: string | null): value is Experience {
  return EXPERIENCE_OPTIONS.some((option) => option.value === value);
}

function readPreference(): { experience: Experience; preferenceSaved: boolean } {
  try {
    const value = localStorage.getItem(EXPERIENCE_STORAGE_KEY);
    return { experience: isExperience(value) ? value : "standard", preferenceSaved: true };
  } catch {
    return { experience: "standard", preferenceSaved: false };
  }
}

type ExperienceContextValue = {
  experience: Experience;
  setExperience: (value: Experience) => void;
  preferenceSaved: boolean;
};
const ExperienceContext = createContext<ExperienceContextValue | null>(null);

export function ExperienceProvider({ children }: { children: ReactNode }) {
  const [preference, setPreference] = useState(readPreference);
  const setExperience = useCallback((experience: Experience) => {
    let preferenceSaved = true;
    try {
      localStorage.setItem(EXPERIENCE_STORAGE_KEY, experience);
    } catch {
      preferenceSaved = false;
    }
    setPreference({ experience, preferenceSaved });
  }, []);
  useEffect(() => {
    document.documentElement.dataset.experience = preference.experience;
  }, [preference.experience]);
  useEffect(() => {
    const sync = (event: StorageEvent) => {
      if (event.key === EXPERIENCE_STORAGE_KEY || event.key === null)
        setPreference(readPreference());
    };
    addEventListener("storage", sync);
    return () => removeEventListener("storage", sync);
  }, []);
  return (
    <ExperienceContext.Provider value={{ ...preference, setExperience }}>
      {children}
    </ExperienceContext.Provider>
  );
}

export function useExperience(): ExperienceContextValue {
  const value = useContext(ExperienceContext);
  if (!value) throw new Error("ExperienceProvider is required");
  return value;
}

export function ExperienceSwitcher() {
  const { experience, setExperience, preferenceSaved } = useExperience();
  return (
    <label className="experience-switcher">
      <span>表示モード</span>
      <select
        className="experience-select"
        aria-label="表示モード"
        value={experience}
        onChange={(event) => {
          if (isExperience(event.target.value)) setExperience(event.target.value);
        }}
      >
        {EXPERIENCE_OPTIONS.map((option) => (
          <option key={option.value} value={option.value}>
            表示：{option.label}
          </option>
        ))}
      </select>
      {!preferenceSaved && (
        <span
          className="experience-unsaved"
          role="status"
          title="ブラウザに保存できないため、今回の表示にだけ反映します。"
        >
          今回のみ
        </span>
      )}
    </label>
  );
}

export function ExperienceSettings() {
  const { experience, setExperience, preferenceSaved } = useExperience();
  return (
    <div className="flow">
      <p className="muted">
        右上からいつでも切り替えられます。ニュース・予測・学習データは共通です。
      </p>
      <div className="experience-options" role="group" aria-label="表示モードの選択">
        {EXPERIENCE_OPTIONS.map((option) => (
          <button
            type="button"
            className="experience-option"
            aria-pressed={experience === option.value}
            key={option.value}
            onClick={() => setExperience(option.value)}
          >
            <strong>
              表示：{option.label}
              {experience === option.value ? " · 選択中" : ""}
            </strong>
            <span>{option.description}</span>
          </button>
        ))}
      </div>
      <p className="small muted">
        {preferenceSaved
          ? "選んだ表示はこのブラウザに保存されます。実データ／デモの切り替えとは別の設定です。"
          : "このブラウザでは表示設定を保存できません。今回の表示は切り替えられますが、再読み込みすると標準に戻ります。"}
      </p>
      <p className="small muted">
        表示を変えても、予測の採用条件や確認が必要な情報は省略しません。
      </p>
    </div>
  );
}
