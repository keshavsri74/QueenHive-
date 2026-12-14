"use client";

import { useEffect, useState, useCallback, useMemo } from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { CompetitorList } from "./CompetitorList";
import { SearchFilterBar } from "@/app/components/competitors/SearchFilterBar";
import { AgentInsightToast } from "@/app/components/competitors/AgentInsightToast";
import { Plus, ArrowUpDown } from "lucide-react";
import { useAuth } from "@/app/contexts/AuthContext";
import { getCompetitorProfiles, getLatestDashboard, type CompetitorProfile } from "@/app/lib/api";

export function CompetitorSearchContent() {
    const searchParams = useSearchParams();
    const queryParam = searchParams.get("q") || "";
    const { user, loading: authLoading } = useAuth();
    const [profiles, setProfiles] = useState<CompetitorProfile[]>([]);
    const [isLoading, setIsLoading] = useState(true);
    const [error, setError] = useState<string | null>(null);
    const [searchQuery, setSearchQuery] = useState(queryParam);
    const [selectedIndustry, setSelectedIndustry] = useState("All");
    const [selectedLocation, setSelectedLocation] = useState("All");
    const [minRevenue, setMinRevenue] = useState(1);
    const [maxRevenue, setMaxRevenue] = useState(500);
    const [sortBy, setSortBy] = useState<"relevance" | "name">("relevance");
    const [realInsight, setRealInsight] = useState<{ company?: string; message?: string } | null>(null);

    useEffect(() => {
        if (queryParam) {
            setSearchQuery(queryParam);
        }
    }, [queryParam]);

    const fetchProfiles = useCallback(async () => {
        if (!user?.id) {
            setIsLoading(false);
            return;
        }
        setIsLoading(true);
        setError(null);
        try {
            const [profilesRes, dashboardRes] = await Promise.allSettled([
                getCompetitorProfiles(user.id),
                getLatestDashboard(user.id)
            ]);

            if (profilesRes.status === "fulfilled") {
                setProfiles(profilesRes.value?.profiles || []);
            } else {
                setError("Failed to load competitor profiles");
            }

            if (dashboardRes.status === "fulfilled" && dashboardRes.value?.dashboard) {
                const intel = dashboardRes.value.dashboard.agent_intel as { insights?: (string | { message?: string; text?: string })[] } | undefined;
                if (intel?.insights && intel.insights.length > 0) {
                    const first = intel.insights[0];
                    const msg = typeof first === "string" ? first : first.message || first.text;
                    if (msg) {
                        setRealInsight({ message: msg });
                    }
                }
            }
        } catch (err) {
            console.error(err);
            setError(err instanceof Error ? err.message : "Failed to load competitors");
        } finally {
            setIsLoading(false);
        }
    }, [user?.id]);

    useEffect(() => {
        if (!authLoading) {
            if (user?.id) {
                fetchProfiles();
            } else {
                setIsLoading(false);
            }
        }
    }, [fetchProfiles, user?.id, authLoading]);

    // Refresh competitor list when analysis page signals that new data has been persisted
    useEffect(() => {
        const handleCompetitorsUpdated = () => {
            if (user?.id) {
                fetchProfiles();
            }
        };
        window.addEventListener("competitors:updated", handleCompetitorsUpdated);
        return () => {
            window.removeEventListener("competitors:updated", handleCompetitorsUpdated);
        };
    }, [fetchProfiles, user?.id]);

    const availableIndustries = useMemo(() => {
        const set = new Set<string>();
        for (const p of profiles) {
            const ind = (p.competitor_data as Record<string, unknown> | undefined)?.industry;
            if (typeof ind === "string" && ind.trim()) {
                set.add(ind.trim());
            }
        }
        return Array.from(set);
    }, [profiles]);

    const availableLocations = useMemo(() => {
        const set = new Set<string>();
        for (const p of profiles) {
            const loc = p.location || (p.competitor_data as Record<string, unknown> | undefined)?.location;
            if (typeof loc === "string" && loc.trim() && loc.trim().toLowerCase() !== "unknown") {
                set.add(loc.trim());
            }
        }
        return Array.from(set).sort();
    }, [profiles]);

    const filteredProfiles = useMemo(() => {
        return profiles.filter((comp) => {
            const data = (comp.competitor_data || {}) as Record<string, unknown>;

            // Search query match
            if (searchQuery.trim()) {
                const q = searchQuery.toLowerCase().trim();
                const matches = [
                    comp.competitor_name,
                    comp.canonical_domain,
                    data.website as string,
                    comp.competitor_gst,
                    data.industry as string,
                    comp.location,
                    comp.competitor_description
                ].some((field) => typeof field === "string" && field.toLowerCase().includes(q));

                if (!matches) return false;
            }

            // Industry filter
            if (selectedIndustry !== "All") {
                const ind = (data.industry as string) || "";
                if (ind.toLowerCase() !== selectedIndustry.toLowerCase()) {
                    return false;
                }
            }

            // Location filter
            if (selectedLocation !== "All") {
                const loc = comp.location || (data.location as string) || "";
                if (!loc.toLowerCase().includes(selectedLocation.toLowerCase())) {
                    return false;
                }
            }

            // Revenue filter (only apply if numeric revenue exists on the competitor)
            if (minRevenue > 1 || maxRevenue < 500) {
                const rev = data.revenue;
                if (typeof rev === "number") {
                    if (rev < minRevenue || rev > maxRevenue) {
                        return false;
                    }
                }
            }

            return true;
        }).sort((a, b) => {
            if (sortBy === "name") {
                const nameA = a.competitor_name || "";
                const nameB = b.competitor_name || "";
                return nameA.localeCompare(nameB);
            }
            const dataA = (a.competitor_data || {}) as Record<string, unknown>;
            const dataB = (b.competitor_data || {}) as Record<string, unknown>;
            const relA = typeof dataA.relevance === "number" ? dataA.relevance : 0;
            const relB = typeof dataB.relevance === "number" ? dataB.relevance : 0;
            return relB - relA;
        });
    }, [profiles, searchQuery, selectedIndustry, selectedLocation, minRevenue, maxRevenue, sortBy]);

    const handleClearFilters = () => {
        setSearchQuery("");
        setSelectedIndustry("All");
        setSelectedLocation("All");
        setMinRevenue(1);
        setMaxRevenue(500);
    };

    return (
        <>
            <div className="w-full flex flex-wrap justify-between gap-3 mb-6">
                <div className="flex flex-col gap-2">
                    <h1 className="text-slate-900 dark:text-white text-3xl md:text-4xl font-black leading-tight tracking-tight">
                        Competitor Search
                    </h1>
                    <p className="text-slate-500 dark:text-slate-400 text-base font-normal">
                        Analyze market rivals and discover insights with AI-driven data.
                    </p>
                </div>
                <div className="flex items-end">
                    <Link
                        href="/analysis"
                        className="bg-primary hover:bg-primary-hover text-white px-4 py-2.5 rounded-xl text-sm font-bold flex items-center gap-2 shadow-xs shadow-primary/25 transition-all active:scale-98"
                    >
                        <Plus size={18} />
                        New Analysis Project
                    </Link>
                </div>
            </div>

            <SearchFilterBar
                searchQuery={searchQuery}
                onSearchChange={setSearchQuery}
                selectedIndustry={selectedIndustry}
                onIndustryChange={setSelectedIndustry}
                selectedLocation={selectedLocation}
                onLocationChange={setSelectedLocation}
                minRevenue={minRevenue}
                maxRevenue={maxRevenue}
                onRevenueChange={(min, max) => {
                    setMinRevenue(min);
                    setMaxRevenue(max);
                }}
                onClear={handleClearFilters}
                availableIndustries={availableIndustries}
                availableLocations={availableLocations}
            />

            <div className="w-full flex justify-between items-center mb-4 px-2">
                <h3 className="text-slate-900 dark:text-white font-bold text-base md:text-lg flex items-center gap-2">
                    Search Results
                    <span className="bg-slate-200/80 dark:bg-dark-border text-slate-600 dark:text-slate-400 text-xs px-2 py-0.5 rounded-full font-mono">
                        {filteredProfiles.length}
                    </span>
                </h3>
                <div className="flex items-center gap-2">
                    <span className="text-slate-500 dark:text-slate-400 text-xs md:text-sm">Sort by:</span>
                    <button
                        type="button"
                        onClick={() => setSortBy((prev) => (prev === "relevance" ? "name" : "relevance"))}
                        className="flex items-center gap-1 text-slate-700 dark:text-white text-xs md:text-sm font-semibold hover:text-primary transition-colors cursor-pointer"
                    >
                        {sortBy === "relevance" ? "Relevance" : "Name"}
                        <ArrowUpDown size={14} />
                    </button>
                </div>
            </div>

            <CompetitorList
                profiles={filteredProfiles}
                isLoading={isLoading}
                error={error}
                onRetry={fetchProfiles}
            />

            {realInsight && <AgentInsightToast insight={realInsight} />}
        </>
    );
}
