"use client";

import { useState, Suspense, useEffect } from "react";
import { useSearchParams } from "next/navigation";
import { Sidebar } from "@/app/components/Sidebar";
import { Header } from "@/app/components/Header";
import { AnalysisInputPanel } from "@/app/components/analysis/AnalysisInputPanel";
import { AnalysisResultsPanel } from "@/app/components/analysis/AnalysisResultsPanel";
import { AnalysisData, AnalysisFormData, Competitor } from "@/app/types";
import { useAuth } from "@/app/contexts/AuthContext";
import { useToast } from "@/app/contexts/ToastContext";
import { runAnalysis, getCompetitorProfiles, type CompetitorProfile, getUserProfile, saveUserProfile } from "@/app/lib/api";

const CITY_COORDINATES: Record<string, { lat: number; lng: number }> = {
    hyderabad: { lat: 17.3850, lng: 78.4867 },
    bengaluru: { lat: 12.9716, lng: 77.5946 },
    bangalore: { lat: 12.9716, lng: 77.5946 },
    mumbai: { lat: 19.0760, lng: 72.8777 },
    delhi: { lat: 28.6139, lng: 77.2090 },
    chennai: { lat: 13.0827, lng: 80.2707 },
    kolkata: { lat: 22.5726, lng: 88.3639 },
    pune: { lat: 18.5204, lng: 73.8567 },
    ahmedabad: { lat: 23.0225, lng: 72.5714 },
    gurugram: { lat: 28.4595, lng: 77.0266 },
    gurgaon: { lat: 28.4595, lng: 77.0266 },
    noida: { lat: 28.5355, lng: 77.3910 },
    jaipur: { lat: 26.9124, lng: 75.7873 },
    kochi: { lat: 9.9312, lng: 76.2673 },
};

function getCoordinatesForLocation(locStr?: string): { lat: number; lng: number } {
    if (!locStr) return { lat: 17.3850, lng: 78.4867 };
    const lower = locStr.toLowerCase();
    for (const [city, coords] of Object.entries(CITY_COORDINATES)) {
        if (lower.includes(city)) return coords;
    }
    return { lat: 17.3850, lng: 78.4867 };
}

function MarketAnalysisContent() {
    const searchParams = useSearchParams();
    const initialQuery = searchParams.get("q") || searchParams.get("query") || "";
    const { user, session } = useAuth();
    const { showToast } = useToast();
    const [analysisData, setAnalysisData] = useState<AnalysisData | null>(null);
    const [savedProfile, setSavedProfile] = useState<AnalysisFormData | null>(null);
    const [isLoading, setIsLoading] = useState(false);

    // 1. Hydrate saved analysis data for the authenticated user from storage
    useEffect(() => {
        if (typeof window === "undefined") return;
        const storageKey = user?.id ? `queen_hive_analysis_${user.id}` : "queen_hive_analysis_last";
        const saved = localStorage.getItem(storageKey);
        if (saved) {
            try {
                const parsed = JSON.parse(saved);
                setAnalysisData(parsed);
            } catch (e) {
                console.error("Failed to parse cached analysis data", e);
            }
        }
    }, [user?.id]);

    // 2. Fetch authenticated user's target business profile
    useEffect(() => {
        if (!user?.id) return;
        let isMounted = true;

        const token = session?.access_token;
        getUserProfile(user.id, token)
            .then((res) => {
                if (isMounted && res?.profile) {
                    setSavedProfile({
                        description: res.profile.description || "",
                        industry: res.profile.industry || "",
                        location: res.profile.location || "",
                        audience: res.profile.audience || ""
                    });
                }
            })
            .catch((err) => {
                console.log("No saved business profile found or failed to load:", err.message);
            });

        return () => {
            isMounted = false;
        };
    }, [user?.id, session?.access_token]);

    const handleSaveProfile = async (formData: AnalysisFormData): Promise<boolean> => {
        if (!user?.id) {
            throw new Error("User must be authenticated to save profile");
        }
        const token = session?.access_token;
        await saveUserProfile(user.id, {
            description: formData.description,
            industry: formData.industry,
            location: formData.location,
            audience: formData.audience,
            company_name: user?.user_metadata?.company_name || user?.user_metadata?.full_name || undefined
        }, token);
        setSavedProfile(formData);
        return true;
    };

    const handleAnalyze = async (formData: AnalysisFormData) => {
        if (!user?.id) {
            showToast("error", "Sign In Required", "Please sign in to run a competitor analysis.");
            return;
        }

        setIsLoading(true);
        try {
            const result = await runAnalysis({
                message: formData.description.trim(),
                user_id: user.id,
                company_name: user.user_metadata?.company_name || user.user_metadata?.full_name || "My Business",
                email: user.email || "",
                industry: formData.industry || undefined,
                location: formData.location || undefined,
                audience: formData.audience || undefined,
            });

            // Fetch persisted competitor profiles to link canonical competitor_id and watchlist status
            let dbProfiles: CompetitorProfile[] = [];
            try {
                const profilesRes = await getCompetitorProfiles(user.id);
                dbProfiles = profilesRes?.profiles || [];
            } catch (err) {
                console.warn("Could not fetch user competitor profiles:", err);
            }

            // Extract multi-agent outputs from backend orchestrator
            const scraperComps = ((result.agent_outputs as Record<string, unknown>)?.scraper as { competitors_data?: Record<string, unknown>[] })?.competitors_data || [];
            const researchComps = ((result.agent_outputs as Record<string, unknown>)?.research as { competitors?: Record<string, unknown>[] })?.competitors || [];
            const companyInfo = ((result.agent_outputs as Record<string, unknown>)?.research as { company_info?: Record<string, string> })?.company_info || {};

            const rawComps = scraperComps.length > 0 ? scraperComps : researchComps;
            const center = getCoordinatesForLocation(formData.location || companyInfo.location);

            const competitors: Competitor[] = rawComps.map((comp: Record<string, unknown>, idx: number) => {
                const rc = researchComps.find(
                    (r: Record<string, unknown>) => String(r.name || "").toLowerCase() === String(comp.name || "").toLowerCase()
                ) || {};
                const compName = String(comp.name || rc.name || `Competitor ${idx + 1}`);
                const lowerName = compName.toLowerCase();

                // Match against persisted competitor profiles in Supabase
                const matchedProfile = dbProfiles.find((p) => {
                    if (p.competitor_name && p.competitor_name.toLowerCase() === lowerName) return true;
                    if (p.normalized_name && lowerName.includes(p.normalized_name.toLowerCase())) return true;
                    if (p.canonical_domain && (comp.website || rc.website) && String(comp.website || rc.website).includes(p.canonical_domain)) return true;
                    return false;
                });

                const rawWebsite = String(comp.website || rc.website || matchedProfile?.competitor_data?.website || matchedProfile?.canonical_domain || "");
                const competitorId = matchedProfile?.competitor_id;
                const isWatched = matchedProfile?.is_watched ?? false;
                const watchlistId = matchedProfile?.watchlist_id;

                const angle = (idx * 2 * Math.PI) / Math.max(1, rawComps.length);
                const radius = 0.02 + (idx % 3) * 0.01;
                const lat = Number((center.lat + Math.cos(angle) * radius).toFixed(6));
                const lng = Number((center.lng + Math.sin(angle) * radius).toFixed(6));

                const pricing = String(comp.pricing || "");
                const hasDisclosedPricing = Boolean(pricing && pricing !== "Pricing not publicly disclosed online");

                // Truthful role, rating, and pricing (no synthetic/fake data)
                const role = typeof comp.role === "string"
                    ? comp.role
                    : typeof rc.role === "string"
                    ? rc.role
                    : undefined;

                const rating = typeof comp.rating === "string"
                    ? comp.rating
                    : typeof rc.rating === "string"
                    ? rc.rating
                    : undefined;

                return {
                    competitorId,
                    name: compName,
                    website: rawWebsite || undefined,
                    logoUrl: rawWebsite ? `https://logo.clearbit.com/${rawWebsite.replace(/^https?:\/\//, "").replace(/\/.*$/, "")}` : undefined,
                    role,
                    roleColor: "blue",
                    description: hasDisclosedPricing
                        ? pricing
                        : (comp.industry || rc.industry
                            ? `${comp.industry || rc.industry} • ${comp.location || rc.location || "Local"}`
                            : String(rc.reason || "Competitor identified in target market")),
                    distance: String(comp.location || rc.location || "Local region"),
                    rating: rating || "Unlisted",
                    price: hasDisclosedPricing ? pricing : "Pricing: Not available",
                    similarity: undefined, // Omit fake similarity formula
                    lat,
                    lng,
                    address: String(comp.location || rc.location || `${center.lat.toFixed(2)}, ${center.lng.toFixed(2)}`),
                    isWatched,
                    watchlistId
                };
            });

            const count = competitors.length;
            const saturation: "High" | "Medium" | "Low" =
                count >= 4 ? "High" : count >= 2 ? "Medium" : "Low";

            const mappedData: AnalysisData = {
                marketSaturation: saturation,
                competitorCount: count,
                avgPricingTier: "Market Rate",
                avgPricingLabel: count > 0 ? "Competitive Market Signals" : "Pending Signals",
                summary: result.dashboard_metrics?.context ||
                    `QueenHive multi-agent swarm synthesized ${count} competitor profiles with real-time public signals, GST verification, and market positioning.`,
                competitors,
                locationCenter: center
            };

            setAnalysisData(mappedData);
            showToast("success", "Analysis Complete", `Synthesized live intelligence for ${count} competitors.`);
            // Signal any mounted Competitor Search view to refresh its data from Supabase
            if (typeof window !== "undefined") {
                window.dispatchEvent(new CustomEvent("competitors:updated"));
            }
        } catch (error) {
            console.error("Failed to analyze:", error);
            showToast("error", "Analysis Failed", error instanceof Error ? error.message : "Failed to run analysis");
        } finally {
            setIsLoading(false);
        }
    };

    return (
        <div className="flex h-screen w-full overflow-hidden bg-slate-50 dark:bg-dark-bg transition-colors duration-200">
            <Sidebar />
            <main className="flex-1 flex flex-col overflow-hidden relative">
                <Header title="Market Analysis" showSearch={true} />
                <div className="flex flex-1 overflow-hidden relative">
                    <AnalysisInputPanel 
                        onAnalyze={handleAnalyze} 
                        isLoading={isLoading} 
                        initialQuery={initialQuery} 
                        initialProfile={savedProfile}
                        onSaveProfile={handleSaveProfile} 
                    />
                    <AnalysisResultsPanel data={analysisData} isLoading={isLoading} />
                </div>
            </main>
        </div>
    );
}

export default function MarketAnalysisPage() {
    return (
        <Suspense fallback={
            <div className="flex h-screen w-full items-center justify-center bg-slate-50 dark:bg-dark-bg">
                <div className="text-xs text-slate-500 font-medium">Loading analysis workspace...</div>
            </div>
        }>
            <MarketAnalysisContent />
        </Suspense>
    );
}
