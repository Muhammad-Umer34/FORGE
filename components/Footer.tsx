// Multi-column website footer with brand summary, categorized navigation links, newsletter signup, and copyright notice

"use client"

import React, { useState } from "react"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Mail, ArrowRight, CheckCircle2, Globe } from "lucide-react"
import { cn } from "@/lib/utils"
import { socialItems, type SocialHandlesMap } from "@/components/SocialLinksBar"

export interface FooterColumn {
  title: string
  links: { label: string; href: string }[]
}

export interface FooterProps {
  brandName?: string
  description?: string
  columns?: FooterColumn[]
  newsletterTitle?: string
  newsletterSubtitle?: string
  onNewsletterSubmit?: (email: string) => Promise<void> | void
  copyright?: string
  /** The owner's social networks (network -> handle or link). None given: no icons are drawn. */
  socials?: SocialHandlesMap
  /** Layout chosen in the site's design direction (D-224): brand and link columns, or everything centred. */
  variant?: "columns" | "centred"
  className?: string
}

export function Footer({
  brandName = "FORGE",
  description = "The next-generation AI web engine that turns natural language ideas into production-ready full stack web applications with live WebContainers preview.",
  columns = [
    {
      title: "Product",
      links: [
        { label: "AI Generator", href: "#" },
        { label: "Section Library", href: "#library" },
        { label: "WebContainers", href: "#" },
        { label: "Live Preview", href: "#" },
      ],
    },
    {
      title: "Resources",
      links: [
        { label: "Documentation", href: "#" },
        { label: "Next.js Integration", href: "#" },
        { label: "Tailwind Styling", href: "#" },
        { label: "API Reference", href: "#" },
      ],
    },
    {
      title: "Company",
      links: [
        { label: "About Us", href: "#about" },
        { label: "Pricing", href: "#pricing" },
        { label: "Contact", href: "#contact" },
        { label: "Careers", href: "#" },
      ],
    },
  ],
  newsletterTitle = "Stay Updated",
  newsletterSubtitle = "Get the latest component additions, prompt recipes, and engine upgrades directly to your inbox.",
  onNewsletterSubmit,
  copyright = `© ${new Date().getFullYear()} FORGE Technologies Inc. All rights reserved.`,
  socials,
  variant = "columns",
  className,
}: FooterProps) {
  const [email, setEmail] = useState("")
  const [isSubscribed, setIsSubscribed] = useState(false)
  const [isSubmitting, setIsSubmitting] = useState(false)

  const handleSubscribe = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!email) return

    setIsSubmitting(true)
    try {
      if (onNewsletterSubmit) {
        await onNewsletterSubmit(email)
      } else {
        await new Promise((resolve) => setTimeout(resolve, 600))
      }
      setIsSubscribed(true)
      setEmail("")
    } catch {
      // Ignore
    } finally {
      setIsSubmitting(false)
    }
  }

  return (
    <footer
      className={cn(
        "w-full bg-muted text-muted-foreground border-t border-border pt-16 pb-12",
        className
      )}
    >
      <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
        <div
          className={cn(
            "grid grid-cols-1 gap-10 pb-12 border-b border-border",
            variant === "centred"
              ? "text-center justify-items-center [&_p]:mx-auto [&_ul]:items-center"
              : "md:grid-cols-2 lg:grid-cols-12 lg:gap-8"
          )}
        >
          {/* Brand Col (4 cols) */}
          <div className={cn("space-y-4", variant === "columns" && "lg:col-span-4")}>
            <div className="flex items-center gap-2 font-bold text-xl text-foreground">
              <div className="h-8 w-8 rounded-lg bg-primary flex items-center justify-center text-primary-foreground font-black text-sm">
                {brandName.charAt(0)}
              </div>
              <span>{brandName}</span>
            </div>

            <p className="text-xs sm:text-sm text-muted-foreground leading-relaxed max-w-sm">
              {description}
            </p>

            {/* Social icons: only the networks the owner gave (D-277) */}
            {socialItems(socials).length > 0 && (
              <div className="flex items-center gap-3 pt-2">
                {socialItems(socials).map((item) => (
                  <a
                    key={item.key}
                    href={item.url}
                    target="_blank"
                    rel="noreferrer"
                    className="h-8 w-8 rounded-lg bg-background hover:bg-card border border-border text-muted-foreground hover:text-foreground flex items-center justify-center transition-colors"
                    aria-label={item.name}
                  >
                    {item.icon("h-4 w-4")}
                  </a>
                ))}
              </div>
            )}
          </div>

          {/* Navigation Columns (5 cols) */}
          <div className={cn("grid grid-cols-2 sm:grid-cols-3 gap-8", variant === "columns" && "lg:col-span-5")}>
            {columns.map((col, idx) => (
              <div key={idx} className="space-y-3">
                <h4 className="font-semibold text-xs text-foreground uppercase tracking-wider">
                  {col.title}
                </h4>
                <ul className="space-y-2 text-xs sm:text-sm">
                  {col.links.map((link, lIdx) => (
                    <li key={lIdx}>
                      <a
                        href={link.href}
                        className="text-muted-foreground hover:text-foreground transition-colors"
                      >
                        {link.label}
                      </a>
                    </li>
                  ))}
                </ul>
              </div>
            ))}
          </div>

          {/* Newsletter Column (3 cols) */}
          <div className={cn("space-y-3", variant === "columns" && "lg:col-span-3")}>
            <h4 className="font-semibold text-xs text-foreground uppercase tracking-wider">
              {newsletterTitle}
            </h4>
            <p className="text-xs text-muted-foreground leading-relaxed">
              {newsletterSubtitle}
            </p>

            {isSubscribed ? (
              <div className="flex items-center gap-2 p-3 rounded-lg bg-success/10 border border-success/30 text-success text-xs">
                <CheckCircle2 className="h-4 w-4 shrink-0" />
                <span>Thanks for subscribing!</span>
              </div>
            ) : (
              <form onSubmit={handleSubscribe} className="space-y-2">
                <div className="flex gap-2">
                  <Input
                    type="email"
                    placeholder="you@company.com"
                    value={email}
                    onChange={(e) => setEmail(e.target.value)}
                    required
                    className="bg-background border-input text-foreground placeholder:text-muted-foreground text-xs h-9"
                  />
                  <Button
                    type="submit"
                    size="sm"
                    disabled={isSubmitting}
                    className="h-9 px-3 shrink-0"
                  >
                    <ArrowRight className="h-4 w-4" />
                  </Button>
                </div>
              </form>
            )}
          </div>
        </div>

        {/* Copyright Bottom Bar */}
        <div className="pt-8 flex flex-col sm:flex-row items-center justify-between gap-4 text-xs text-muted-foreground">
          <p>{copyright}</p>
          <div className="flex items-center gap-6">
            <a href="#" className="hover:text-foreground transition-colors">
              Privacy Policy
            </a>
            <a href="#" className="hover:text-foreground transition-colors">
              Terms of Service
            </a>
            <a href="#" className="hover:text-foreground transition-colors">
              Cookie Settings
            </a>
          </div>
        </div>
      </div>
    </footer>
  )
}
