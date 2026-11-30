// D:\FYP\FORGE-1\frontend\src\app\projects\[projectId]\details\page.tsx
import { Suspense } from "react";
import type { Metadata } from "next";
import { PageLoading, RequireAuth } from "@/components/auth/RequireAuth";
import { BusinessDetails } from "@/components/projects/BusinessDetails";

export const metadata: Metadata = { title: "Business details — FORGE" };

export default function BusinessDetailsPage({ params }: { params: Promise<{ projectId: string }> }) {
  return (
    <RequireAuth>
      <Suspense fallback={<PageLoading label="Opening your business details" />}>
        <BusinessDetails params={params} />
      </Suspense>
    </RequireAuth>
  );
}
