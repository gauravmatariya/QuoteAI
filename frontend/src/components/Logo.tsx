import React from "react";

export type LogoVariant = "mark" | "wordmark" | "monochrome";

interface LogoProps {
  variant?: LogoVariant;
  size?: number;
  className?: string;
}

export const Logo: React.FC<LogoProps> = ({
  variant = "wordmark",
  size = 32,
  className = "",
}) => {
  const isMono = variant === "monochrome";

  const markSvg = (
    <svg
      width={size}
      height={size}
      viewBox="0 0 40 40"
      fill="none"
      aria-hidden="true"
      className="quoteai-logo-svg"
    >
      <rect
        width="40"
        height="40"
        rx="10"
        fill={isMono ? "currentColor" : "#12233F"}
        fillOpacity={isMono ? 0.12 : 1}
        stroke={isMono ? "currentColor" : "none"}
        strokeOpacity={isMono ? 0.35 : 0}
        strokeWidth={isMono ? 1.5 : 0}
      />
      <path
        d="M19.5 8.5C13.15 8.5 8 13.65 8 20C8 26.35 13.15 31.5 19.5 31.5C22.45 31.5 25.14 30.39 27.18 28.56"
        stroke={isMono ? "currentColor" : "#FFFFFF"}
        strokeWidth="2.75"
        strokeLinecap="round"
      />
      <path
        d="M31 20C31 13.65 25.85 8.5 19.5 8.5"
        stroke={isMono ? "currentColor" : "#FFFFFF"}
        strokeWidth="2.75"
        strokeLinecap="round"
      />
      <path
        d="M25.5 26L31.5 32"
        stroke={isMono ? "currentColor" : "#304DD8"}
        strokeWidth="3.2"
        strokeLinecap="round"
      />
      {/* Opening quotation accent forming top-left shoulder */}
      <path
        d="M9.5 9C7.85 9 6.5 10.35 6.5 12V14.5H9.5C10.88 14.5 12 13.38 12 12V11.5C12 10.12 10.88 9 9.5 9Z"
        fill={isMono ? "currentColor" : "#304DD8"}
      />
      {/* Two aligned catalogue rows inside Q */}
      <rect
        x="13.2"
        y="15.8"
        width="2.8"
        height="2.8"
        rx="0.7"
        fill={isMono ? "currentColor" : "#087458"}
      />
      <rect
        x="17.5"
        y="16.1"
        width="9"
        height="2.2"
        rx="1.1"
        fill={isMono ? "currentColor" : "#FFFFFF"}
      />
      <rect
        x="13.2"
        y="21.4"
        width="2.8"
        height="2.8"
        rx="0.7"
        fill={isMono ? "currentColor" : "#304DD8"}
      />
      <rect
        x="17.5"
        y="21.7"
        width="7.2"
        height="2.2"
        rx="1.1"
        fill={isMono ? "currentColor" : "#CBD5E1"}
        fillOpacity={isMono ? 0.65 : 1}
      />
    </svg>
  );

  if (variant === "mark") {
    return (
      <span className={`inline-flex items-center ${className}`} aria-label="QuoteAI">
        {markSvg}
      </span>
    );
  }

  return (
    <span className={`quoteai-wordmark ${className}`}>
      {markSvg}
      <span className="quoteai-wordmark-text">
        <span className="quoteai-wordmark-name">Quote</span>
        <span className={isMono ? "quoteai-wordmark-ai-mono" : "quoteai-wordmark-ai"}>AI</span>
      </span>
    </span>
  );
};
