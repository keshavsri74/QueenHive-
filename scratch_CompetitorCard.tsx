"use client";

import Image from "next/image";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { TrendingUp, MoveRight, Bot, Bookmark, ChevronRight, ExternalLink } from "lucide-react";
import { addToWatchlist, removeFromWatchlist, getUserWatchlist } from "@/app/lib/api";
import { useAuth } from "@/app/contexts/AuthContext";
import { useState, useEffect } from "react";
import { useToast } from "@/app/contexts/ToastContext";

export interface CompetitorCardProps {
    competitorId?: string;
    name: string;
    website?: string;
    logoUrl?: string;
    sector: string;
    location: string;
    revenue: string;
    growth?: {
        value: string;
        positive: boolean;
    };
    aiRelevance?: number;
    lowRelevance?: boolean;
    gst?: string;
    isWatched?: boolean;
    watchlistId?: number;
    onWatchlistChange?: () => void;
}

export function CompetitorCard({
    competitorId,
    name,
    website,
    logoUrl,
    sector,
    location,
    revenue,
    growth,
    aiRelevance,
    lowRelevance = false,
    gst,
    isWatched = false,
    watchlistId,
    onWatchlistChange,
}: CompetitorCardProps) {
    const { user } = useAuth();
    const router = useRouter();
    const { showToast } = useToast();
    const [isAdding, setIsAdding] = useState(false);
    const [localWatched, setLocalWatched] = useState(Boolean(isWatched));
    const [currentWatchlistId, setCurrentWatchlistId] = useState<number | undefined>(watchlistId);
    const [logoError, setLogoError] = useState(false);

    useEffect(() => {
        setLocalWatched(Boolean(isWatched));
        setCurrentWatchlistId(watchlistId);
    }, [isWatched, watchlistId]);

    const handleToggleWatchlist = async () => {
        if (!user) {
            showToast("error", "Sign In Required", "Please sign in to manage your watchlist.");
            return;
        }

        if (!competitorId) {
            showToast("error", "Missing Details", "Competitor identifier missing.");
            return;
        }

        setIsAdding(true);
        try {
            if (localWatched) {
                let targetWatchlistId = currentWatchlistId;
                if (!targetWatchlistId) {
                    const resp = await getUserWatchlist(user.id);
                    const found = (resp?.watchlist || []).find(
                        (item) => item.competitor_id === competitorId
                    );
                    if (found) {
                        targetWatchlistId = found.id;
                    }
                }

                if (targetWatchlistId) {
                    await removeFromWatchlist(user.id, targetWatchlistId);
                    setLocalWatched(false);
                    setCurrentWatchlistId(undefined);
                    showToast("info", "Removed from Watchlist", `${name} was removed from your watchlist.`);
                    onWatchlistChange?.();
                } else {
                    showToast("error", "Action Failed", "Could not find watchlist entry to remove.");
                }
            } else {
                const cleanGst = gst && gst.toLowerCase() !== "unlisted" ? gst : undefined;
                const resp = await addToWatchlist(user.id, {
                    competitor_id: competitorId,
                    competitor_gst: cleanGst,
                    priority: 3,
                    trigger_type: "interval",
                });
                setLocalWatched(true);
                setCurrentWatchlistId(resp.watchlist_id);
                showToast("success", "Added to Watchlist", `${name} added to your priority watchlist.`);
                onWatchlistChange?.();
            }
        } catch (err) {
            console.error("Error updating watchlist:", err);
            showToast("error", "Action Failed", err instanceof Error ? err.message : "Failed to update watchlist");
        } finally {
            setIsAdding(false);
        }
    };

    const handleAnalyze = () => {
        router.push(`/analysis?q=${encodeURIComponent(name || "")}`);
    };

    const formattedWebsite = website?.trim()
        ? website.startsWith("http://") || website.startsWith("https://")
            ? website
            : `https://${website}`
        : null;

    return (
        <div
            className={`group relative w-full bg-white/90 dark:bg-dark-surface/90 hover:bg-slate-50/80 dark:hover:bg-dark-hover border border-slate-200/80 dark:border-dark-border rounded-2xl p-4 md:p-5 transition-all duration-200 hover:shadow-md hover:border-primary/30 flex flex-col md:flex-row items-start md:items-center gap-4 ${lowRelevance ? "opacity-90 hover:opacity-100" : ""
                }`}
        >
            {/* Company Info */}
            <div className="flex items-center gap-3.5 min-w-[280px]">
                <div className="size-11 rounded-xl bg-slate-100 dark:bg-dark-bg border border-slate-200/80 dark:border-dark-border p-2 shrink-0 flex items-center justify-center font-bold text-lg text-slate-800 dark:text-white shadow-xs">
                    {logoUrl && !logoError ? (
                        <Image
                            width={50}
                            height={50}
                            alt={`${name || 'Competitor'} logo`}
                            className="w-full h-full object-contain"
                            src={logoUrl}
                            onError={() => setLogoError(true)}
                        />
                    ) : (
                        (name || 'C').charAt(0)
                    )}
                </div>
                <div>
                    <div className="flex items-center gap-1.5 flex-wrap">
                        <h4 className="text-slate-900 dark:text-white font-bold text-sm md:text-base leading-tight">
                            {name || 'Unknown Competitor'}
                        </h4>
                        {formattedWebsite && (
                            <a
                                href={formattedWebsite}
                                target="_blank"
                                rel="noopener noreferrer"
                                className="text-slate-400 hover:text-primary transition-colors inline-flex items-center p-0.5"
                                title={`Visit ${website}`}
                            >
                                <ExternalLink size={13} />
                            </a>
                        )}
                    </div>
                    <div className="flex items-center gap-2 text-slate-500 dark:text-slate-400 text-xs mt-0.5">
                        <span>{sector}</span>
                        <span className="size-1 bg-slate-300 dark:bg-slate-600 rounded-full"></span>
                        <span>{location}</span>
                    </div>
                </div>
            </div>

            {/* Metrics Grid */}
            <div className="flex-1 grid grid-cols-2 md:grid-cols-3 gap-4 w-full md:w-auto mt-4 md:mt-0">
                <div className="flex flex-col">
                    <span className="text-slate-500 dark:text-slate-400 text-xs font-semibold">
                        Est. Revenue
                    </span>
                    <span className="text-slate-900 dark:text-white font-bold text-sm">
                        {revenue}
                    </span>
                </div>
                <div className="flex flex-col">
                    <span className="text-slate-500 dark:text-slate-400 text-xs font-semibold">
                        Growth (YoY)
                    </span>
                    <span
                        className={`text-sm font-bold flex items-center gap-1 ${
                            !growth || growth.value === "N/A"
                                ? "text-slate-400"
                                : growth.positive
                                ? "text-emerald-600 dark:text-emerald-400"
                                : "text-amber-600 dark:text-amber-400"
                        }`}
                    >
                        {growth && growth.value !== "N/A" && (
                            growth.positive ? <TrendingUp size={14} /> : <MoveRight size={14} />
                        )}
                        {growth?.value || "N/A"}
                    </span>
                </div>
                <div className="flex flex-col">
                    <span className="text-slate-500 dark:text-slate-400 text-xs font-semibold">
                        AI Relevance
                    </span>
                    <div className="flex items-center gap-2">
                        {typeof aiRelevance === "number" ? (
                            <>
                                <div className="flex-1 h-1.5 bg-slate-200/80 dark:bg-dark-border rounded-full min-w-[60px] overflow-hidden">
                                    <div
                                        className={`h-full rounded-full ${
                                            lowRelevance ? "bg-slate-400 dark:bg-slate-500" : "bg-primary"
                                        }`}
                                        style={{ width: `${Math.min(100, Math.max(0, aiRelevance))}%` }}
                                    ></div>
                                </div>
                                <span
                                    className={`text-xs font-bold font-mono ${
                                        lowRelevance ? "text-slate-500 dark:text-slate-400" : "text-primary"
                                    }`}
                                >
                                    {aiRelevance}%
                                </span>
                            </>
                        ) : (
                            <span className="text-xs font-bold text-slate-400">N/A</span>
                        )}
                    </div>
                </div>
            </div>

            {/* Actions */}
            <div className="flex items-center gap-2 mt-4 md:mt-0 w-full md:w-auto justify-end border-t md:border-t-0 border-slate-200/80 dark:border-dark-border pt-3 md:pt-0">
                <button
                    onClick={handleAnalyze}
                    className="h-9 px-3.5 rounded-xl bg-primary/10 hover:bg-primary/20 text-primary text-xs font-bold flex items-center gap-1.5 transition-colors border border-primary/20 shadow-xs active:scale-98"
                >
                    <Bot size={16} />
                    Analyze
                </button>
                <button
                    type="button"
                    onClick={handleToggleWatchlist}
                    disabled={isAdding}
                    className={`size-9 rounded-xl flex items-center justify-center transition-colors border ${localWatched ? 'border-primary/40 bg-primary/10 text-primary' : 'border-slate-200/80 dark:border-dark-border text-slate-400 hover:text-slate-700 dark:hover:text-white hover:bg-slate-100 dark:hover:bg-dark-hover'} ${isAdding ? 'opacity-50' : ''}`}
                    title={localWatched ? "Remove from Watchlist" : "Add to Watchlist"}
                >
                    <Bookmark size={18} className={`${isAdding ? 'animate-pulse' : ''} ${localWatched ? 'fill-primary text-primary' : ''}`} />
                </button>
                <Link
                    href={`/competitor-profile?id=${encodeURIComponent(competitorId || gst || "")}`}
                    className="size-9 rounded-xl hover:bg-slate-100 dark:hover:bg-dark-hover border border-slate-200/80 dark:border-dark-border text-slate-400 hover:text-slate-700 dark:hover:text-white flex items-center justify-center transition-colors"
                    title="View Details"
                >
                    <ChevronRight size={18} />
                </Link>
            </div>
        </div>
    );
}
