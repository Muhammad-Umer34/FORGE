import { Suspense } from "react";
import { Studio } from "@/components/Studio";
import { Loading, PageMessage } from "@/components/ui";

export default function StudioPage() {
  // The site id is only known in the browser, so the studio renders there.
  return (
    <Suspense
      fallback={
        <PageMessage>
          <Loading label="Opening your site..." />
        </PageMessage>
      }
    >
      <Studio />
    </Suspense>
  );
}
