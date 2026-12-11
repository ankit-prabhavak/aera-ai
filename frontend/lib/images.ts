/**
 * Image slots. Every image spot in the product is named here with a description of what belongs there.
 * A slot can also hold a short video: set `video` (and `src` as its still frame). To use a real picture: put the file in `public/images/` and set its `src` (for example "/images/hero.jpg").
 * Until then the page shows a labelled placeholder, so nothing looks broken and you know exactly what to add.
 */
export interface ImageSlotConfig {
  src?: string;
  /** Optional short video shown instead of the picture, e.g. "/images/demo.mp4". Use `src` as its poster frame. */
  video?: string;
  alt: string;
  /** What the picture should show. Shown on the placeholder. */
  description: string;
  /** Suggested size so the picture fits without cropping badly. */
  size: string;
}

export const IMAGES = {
  productScreenshot: {
    src: "https://res.cloudinary.com/dwmnyuamv/image/upload/v1797020952/product-screenshot_ahc3b2.jpg",
    video: "https://res.cloudinary.com/dwmnyuamv/video/upload/v1797020981/product-screenshot_osmkkm.mp4",
    alt: "AERA answering a question with cited sources next to the document",
    description:
      "AERA answering a question with cited sources next to the document.",
    size: "1600 x 1000 px",
  },
  featureAnalysis: {
    src: "https://res.cloudinary.com/dwmnyuamv/image/upload/v1797020952/feature-analysis_t1oiu7.jpg",
    alt: "The analysis screen comparing two documents",
    description:
      "Screenshot of the Analyze tab showing a comparison of two documents with the export buttons visible.",
    size: "1200 x 800 px",
  },
  featureTeam: {
    src: "https://res.cloudinary.com/dwmnyuamv/image/upload/v1797020952/feature-team_b3s5zy.jpg",
    alt: "A team working together at a table",
    description:
      "A photo of two or three colleagues around a laptop in a bright office. Natural, not staged.",
    size: "1200 x 900 px",
  },
  useCases: {
    src: "https://res.cloudinary.com/dwmnyuamv/image/upload/v1797020953/use-cases_lz1ef8.jpg",
    alt: "People in different teams using AERA",
    description:
      "A photo or illustration of a support or HR team member at a desk with a document open.",
    size: "1200 x 900 px",
  },
  authLogin: {
    src: "https://res.cloudinary.com/dwmnyuamv/image/upload/v1797020884/auth-login_a0x0ic.jpg",
    alt: "A calm workspace with documents",
    description:
      "A tall photo or illustration for the sign-in side panel: documents and a laptop, soft light.",
    size: "1200 x 1600 px, portrait",
  },
  authRegister: {
    src: "https://res.cloudinary.com/dwmnyuamv/image/upload/v1797020906/auth-register_x6zbio.jpg",
    alt: "A team setting up their knowledge base",
    description:
      "A tall photo or illustration for the sign-up side panel: a team around a shared screen.",
    size: "1200 x 1600 px, portrait",
  },
  dashboardEmpty: {
    src: "https://res.cloudinary.com/dwmnyuamv/image/upload/v1792531274/shade_qqetv3.jpg",
    alt: "An empty bookshelf waiting for documents",
    description:
      "A friendly illustration for the empty dashboard: an open folder or shelf, space for the first document.",
    size: "800 x 600 px",
  },
  cardAnswers: {
    src: "https://res.cloudinary.com/dwmnyuamv/image/upload/v1797020905/card-answers_qsfw4i.jpg",
    alt: "",
    description:
      'Soft background picture behind the "Answers with sources" card: abstract or textured, low contrast, nothing important near the centre.',
    size: "1200 x 600 px (wide card: 1600 x 600)",
  },
  cardAnalysis: {
    src: "https://res.cloudinary.com/dwmnyuamv/image/upload/v1797020906/card-analysis_emscnd.jpg",
    alt: "",
    description:
      'Soft background picture behind the "Summaries, comparisons and extraction" card: abstract or textured, low contrast, nothing important near the centre.',
    size: "1200 x 600 px (wide card: 1600 x 600)",
  },
  cardBriefs: {
    src: "https://res.cloudinary.com/dwmnyuamv/image/upload/v1797020905/card-briefs_rwhcan.jpg",
    alt: "",
    description:
      'Soft background picture behind the "Research briefs you approve" card: abstract or textured, low contrast, nothing important near the centre.',
    size: "1200 x 600 px (wide card: 1600 x 600)",
  },
  cardWorkspaces: {
    src: "https://res.cloudinary.com/dwmnyuamv/image/upload/v1797020926/card-workspaces_tofc81.jpg",
    alt: "",
    description:
      'Soft background picture behind the "Workspaces for each team" card: abstract or textured, low contrast, nothing important near the centre.',
    size: "1200 x 600 px (wide card: 1600 x 600)",
  },
  cardInsights: {
    src: "https://res.cloudinary.com/dwmnyuamv/image/upload/v1797020926/card-insights_mpkn07.jpg",
    alt: "",
    description:
      'Soft background picture behind the "See what your team asks" card: abstract or textured, low contrast, nothing important near the centre.',
    size: "1200 x 600 px (wide card: 1600 x 600)",
  },
  cardExport: {
    src: "https://res.cloudinary.com/dwmnyuamv/image/upload/v1797020926/card-export_vz1qb9.jpg",
    alt: "",
    description:
      'Soft background picture behind the "Take it with you" card: abstract or textured, low contrast, nothing important near the centre.',
    size: "1200 x 600 px (wide card: 1600 x 600)",
  },
} satisfies Record<string, ImageSlotConfig>;

export type ImageName = keyof typeof IMAGES;
