"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

export function Sidebar() {
  const pathname = usePathname();

  // Helper to check if a route is active
  const isActive = (path: string) => {
    if (path === "/" && pathname !== "/") return false;
    return pathname.startsWith(path);
  };

  // Helper for Link styling based on active state
  const getLinkClasses = (path: string) => {
    const active = isActive(path);
    if (active) {
      return "flex items-center gap-md px-md py-sm bg-secondary-container text-on-secondary-container border-r-2 border-primary transition-colors duration-150 cursor-pointer rounded-l-lg";
    }
    return "flex items-center gap-md px-md py-sm text-on-surface-variant hover:text-on-surface hover:bg-surface-container-highest transition-colors duration-150 cursor-pointer active:opacity-80 rounded-lg group";
  };

  const getIconClasses = (path: string) => {
    const active = isActive(path);
    if (active) {
      return "material-symbols-outlined text-[20px] active-icon";
    }
    return "material-symbols-outlined text-[20px] group-hover:text-primary transition-colors";
  };

  return (
    <aside className="h-full w-[240px] fixed left-0 top-0 bg-surface-container-low border-r border-outline-variant hidden md:flex flex-col z-50">
      {/* Header Section */}
      <div className="px-lg py-xl flex items-center gap-sm">
        <div className="w-8 h-8 rounded-lg bg-primary flex items-center justify-center">
          <span
            className="material-symbols-outlined text-on-primary text-[20px]"
            style={{ fontVariationSettings: "'FILL' 1" }}
          >
            monitoring
          </span>
        </div>
        <h1 className="font-headline-md text-headline-md text-primary font-bold tracking-tighter">
          LLM_OBSERVE
        </h1>
      </div>

      {/* Navigation Links */}
      <nav className="flex-1 px-sm space-y-unit">
        <div className="px-md py-xs">
          <span className="font-label-caps text-label-caps text-outline uppercase tracking-widest opacity-60">
            General
          </span>
        </div>

        {/* Home */}
        <Link href="/traces" className={getLinkClasses("/traces")}>
          <span className={getIconClasses("/traces")}>home</span>
          <span className="font-body-md text-body-md font-semibold">Home</span>
        </Link>

        {/* Cost Analysis */}
        <Link href="/cost" className={getLinkClasses("/cost")}>
          <span className={getIconClasses("/cost")}>payments</span>
          <span className="font-body-md text-body-md font-semibold">Cost Analysis</span>
        </Link>

        {/* Trace Explorer */}
        <Link href="/traces" className={getLinkClasses("/traces")}>
          <span className={getIconClasses("/traces")}>timeline</span>
          <span className="font-body-md text-body-md font-semibold">Trace Explorer</span>
        </Link>

      </nav>

      {/* Bottom Section: User Profile */}
      <div className="p-md mt-auto border-t border-outline-variant">

        <div className="flex items-center gap-md px-md py-sm bg-surface-container rounded-xl border border-outline-variant/30">
          <div className="relative">
            <img
              className="w-8 h-8 rounded-full border border-primary/20 object-cover"
              alt="User profile"
              src="https://lh3.googleusercontent.com/aida-public/AB6AXuD2TZqKT6LwUDhmjjXxxEr-OP-WjjsyfdYfc-rfi3iAnfNa8Hue2IsggzXZTk62WdShUWFn73RyQJw4-cySaco8cRNHIdvTpx_UhcWVdbVkvJeN8EOCDhAEu9ia8CZsmoJbTiZmIEh7Thnj9xsDhoMMUKIRU8Ebbfc6xJs8TYV0i4GR9Gf3GlWMYAK2ZY0buOFU2GNIW-tiDIOJt7m9kQf6ISg2g9bNu4-jqR1o6g0Z0zKuPdl3usViGTuSt06Hqi6LiW8zfxOf4TEP"
            />
            <div className="absolute bottom-0 right-0 w-2 h-2 bg-emerald-500 rounded-full border border-surface-container-low"></div>
          </div>
          <div className="flex flex-col overflow-hidden">
            <span className="font-body-md text-body-md font-semibold truncate text-on-surface">
              Alex Chen
            </span>
            <span className="font-label-caps text-label-caps text-on-surface-variant opacity-70 truncate">
              Admin
            </span>
          </div>
        </div>
      </div>
    </aside>
  );
}
