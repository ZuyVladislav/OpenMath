import { Activity, BookOpen, Building2, Cog, Droplets, LayoutGrid, Search, X, Zap } from "lucide-react";
import React, { useEffect, useMemo, useRef, useState } from "react";
import { useI18n } from "../i18n";
import type { ExampleMeta } from "../types";

export type ExampleGroupId =
  | "structural"
  | "mechanical"
  | "thermalFluid"
  | "electrical"
  | "controlPlots";

export const EXAMPLE_GROUP_ORDER: ExampleGroupId[] = [
  "structural",
  "mechanical",
  "thermalFluid",
  "electrical",
  "controlPlots",
];

export const EXAMPLE_GROUP_I18N: Record<ExampleGroupId, string> = {
  structural: "exGroup.structural",
  mechanical: "exGroup.mechanical",
  thermalFluid: "exGroup.thermalFluid",
  electrical: "exGroup.electrical",
  controlPlots: "exGroup.controlPlots",
};

const groupIcons = {
  all: LayoutGrid,
  structural: Building2,
  mechanical: Cog,
  thermalFluid: Droplets,
  electrical: Zap,
  controlPlots: Activity,
};

export function classifyExampleGroup(ex: ExampleMeta): ExampleGroupId {
  const key = `${ex.id} ${ex.title}`.toLowerCase();
  if (/(heatsink|thermal_2d|cryo_lng_tank_and_radiation_shield|cryo|lng_tank|radiation_shield|радиатор|крио|спг)/.test(key)) {
    return "thermalFluid";
  }
  if (
    /(beam|rc_beam|sp63|sp14|sp16|column|baseplate|seismic|enir|eurocode|fem_|fem_frame_3d_gantry_crane|gantry_crane|truss|tripod|von_mises|cfrp|composite|wing_spar|retaining_wall|water_hammer|newmark_seismic_mdof_response|newmark|mdof|winkler_foundation_beam_fem|winkler|fem_plate_hole_stress_concentration|plate_hole|kirsch|балк|сопромат|землян|ферм|мачт|кран|ж\/б|сейсм|пластин|композит|углепласт|колонн|плит|подпорн|гидроудар|ньюмарк|винклер|фундамент|кирш|отверст)/.test(
      key
    )
  ) {
    return "structural";
  }
  if (
    /(shaft|gear|gearbox|reducer|fatigue|weibull|flange|bearing|vessel|pressure|gost34233|gost21354|cnc|ballscrew|servo|slm_laser_additive_and_weldability|slm_laser|additive|weldab|turbine_disk_lame_and_neuber|turbine_disk|neuber|hertz_contact_and_heat_quench_pde|hertz_contact|quench|вал|зубч|редуктор|фланц|подшип|сосуд|устал|чпу|швп|серво|лазер|свариваем|турбин|диск|герц|закалк)/.test(
      key
    )
  ) {
    return "mechanical";
  }
  if (
    /(hydraul|thermal|water|air|heat_exchanger|shell_tube|aerospace|isa_|orbital|гидрав|тепло|теплообмен|аэро|орбит|атмосфер)/.test(
      key
    )
  ) {
    return "thermalFluid";
  }
  if (
    /(elec|cable|pue|rlc|pv_wind|microgrid|battery|ev_battery|электр|кабел|пуэ|солнеч|ветро|микросет|акб|батаре)/.test(
      key
    )
  ) {
    return "electrical";
  }
  return "controlPlots";
}

interface ExamplesGalleryModalProps {
  examples: ExampleMeta[];
  onOpenCurrent: (exampleId: string) => Promise<void> | void;
  onOpenNewTab: (exampleId: string) => Promise<void> | void;
  onClose: () => void;
}

export const ExamplesGalleryModal: React.FC<ExamplesGalleryModalProps> = ({
  examples,
  onOpenCurrent,
  onOpenNewTab,
  onClose,
}) => {
  const { lang, t } = useI18n();
  const [query, setQuery] = useState("");
  const [activeGroup, setActiveGroup] = useState<"all" | ExampleGroupId>("all");
  const [busyId, setBusyId] = useState<string | null>(null);
  const [picked, setPicked] = useState<string | null>(null);
  const inputRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    window.setTimeout(() => inputRef.current?.focus(), 20);
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        onClose();
      }
    };
    window.addEventListener("keydown", onKey, true);
    return () => window.removeEventListener("keydown", onKey, true);
  }, [onClose]);

  const enriched = useMemo(
    () =>
      examples.map((ex) => ({
        ...ex,
        group: classifyExampleGroup(ex),
      })),
    [examples]
  );

  const groupCounts = useMemo(() => {
    const counts: Record<ExampleGroupId, number> = {
      structural: 0,
      mechanical: 0,
      thermalFluid: 0,
      electrical: 0,
      controlPlots: 0,
    };
    for (const item of enriched) {
      counts[item.group] += 1;
    }
    return counts;
  }, [enriched]);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    return enriched.filter((ex) => {
      if (activeGroup !== "all" && ex.group !== activeGroup) return false;
      if (!q) return true;
      const grpLabel = t(EXAMPLE_GROUP_I18N[ex.group]).toLowerCase();
      return (
        ex.id.toLowerCase().includes(q) ||
        ex.title.toLowerCase().includes(q) ||
        (ex.description || "").toLowerCase().includes(q) ||
        grpLabel.includes(q)
      );
    });
  }, [enriched, activeGroup, query, t]);

  const selectedId = picked ?? filtered[0]?.id;

  const handleOpen = async (id: string, inNewTab: boolean) => {
    if (busyId) return;
    setBusyId(id);
    try {
      if (inNewTab) {
        await onOpenNewTab(id);
      } else {
        await onOpenCurrent(id);
      }
      onClose();
    } finally {
      setBusyId(null);
    }
  };

  return (
    <div className="om-modal-backdrop" onMouseDown={onClose}>
      <div
        className="om-modal om-gallery-modal"
        role="dialog"
        aria-modal="true"
        aria-label={t("gallery.title")}
        onMouseDown={(e) => e.stopPropagation()}
      >
        <div className="om-modal-header">
          <h3><BookOpen size={20} />{t("gallery.title")}</h3>
          <button
            type="button"
            className="om-mini-btn"
            aria-label="Закрыть"
            onClick={onClose}
          >
            <X size={16} />
          </button>
        </div>

        <div className="om-gallery-search-row">
          <Search size={16} />
          <input
            ref={inputRef}
            type="text"
            className="om-fn-search-input"
            placeholder={t("gallery.searchPlaceholder")}
            aria-label={t("gallery.searchPlaceholder")}
            value={query}
            onChange={(e) => { setPicked(null); setQuery(e.target.value); }}
          />
          {query && (
            <button
              type="button"
              className="om-mini-btn"
              onClick={() => { setPicked(null); setQuery(""); }}
              title={lang === "en" ? "Clear search" : "Очистить поиск"}
            >
              {lang === "en" ? "Clear" : "Сброс"}
            </button>
          )}
        </div>

        <div className="om-gallery-body">
          <div className="om-gallery-filters" role="tablist" aria-orientation="vertical" aria-label="Отрасли примеров">
            {(["all", ...EXAMPLE_GROUP_ORDER] as const).map((gid) => {
              const Icon = groupIcons[gid];
              return (
                <button
                  key={gid}
                  type="button"
                  role="tab"
                  aria-selected={activeGroup === gid}
                  onClick={() => {
                    setActiveGroup(gid);
                    setPicked(null);
                  }}
                >
                  <Icon size={17} />
                  {gid === "all" ? t("gallery.all") : t(EXAMPLE_GROUP_I18N[gid])}
                  <span>{gid === "all" ? examples.length : groupCounts[gid]}</span>
                </button>
              );
            })}
          </div>
          <div className="om-gallery-grid" key={activeGroup + query}>
            {!filtered.length && <div className="om-gallery-empty">{t("gallery.empty")}</div>}
            {filtered.map((ex) => (
              <article key={ex.id} className="om-gallery-card" data-example-id={ex.id}>
                <button
                  type="button"
                  className="om-gallery-pick"
                  aria-expanded={selectedId === ex.id}
                  title={ex.id}
                  onClick={() => setPicked(selectedId === ex.id ? "" : ex.id)}
                >
                  {ex.title}
                </button>
                {selectedId === ex.id && (
                  <div className="om-gallery-details">
                    <p>{ex.description}</p>
                    <div className="om-gallery-card-actions">
                      <button
                        type="button"
                        className="om-btn om-btn-primary"
                        disabled={busyId !== null}
                        onClick={() => void handleOpen(ex.id, false)}
                      >
                        {busyId === ex.id ? "..." : t("gallery.open")}
                      </button>
                      <button
                        type="button"
                        className="om-btn"
                        disabled={busyId !== null}
                        onClick={() => void handleOpen(ex.id, true)}
                      >
                        {t("gallery.openNewTab")}
                      </button>
                    </div>
                  </div>
                )}
              </article>
            ))}
          </div>
        </div>
        <div className="om-gallery-count" role="status">
          {t("gallery.shown")} {filtered.length} / {examples.length}
        </div>
      </div>
    </div>
  );
};
