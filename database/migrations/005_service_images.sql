ALTER TABLE public.services ADD COLUMN IF NOT EXISTS image_url TEXT;

-- Preserve original illustrations as explicit data, once, for exact seed codes.
-- Runtime display never guesses images from a name/code. Custom URLs win.
UPDATE public.services SET image_url = CASE code
    WHEN 'yoga' THEN '/images/yoga.jpg'
    WHEN 'pilates' THEN '/images/pilates.jpg'
    WHEN 'cycling' THEN '/images/cycling.jpg'
    WHEN 'stretching' THEN '/images/stretching.jpg'
    WHEN 'massage' THEN '/images/massazh.jpg'
    WHEN 'diagnostics' THEN '/images/diagnostics.jpg'
    END
WHERE image_url IS NULL AND code IN ('yoga','pilates','cycling','stretching','massage','diagnostics');
