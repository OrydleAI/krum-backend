-- migrate:up
UPDATE projects
SET arch_canvas_data = COALESCE(arch_canvas_data, '{}'::jsonb)
    || jsonb_build_object(
        'nodes',
        CASE
            WHEN jsonb_typeof(arch_canvas_data->'nodes') = 'array'
            THEN arch_canvas_data->'nodes'
            ELSE '[]'::jsonb
        END,
        'connections',
        CASE
            WHEN jsonb_typeof(arch_canvas_data->'connections') = 'object'
            THEN arch_canvas_data->'connections'
            ELSE '{}'::jsonb
        END,
        'stickyNotes',
        CASE
            WHEN jsonb_typeof(arch_canvas_data->'stickyNotes') = 'array'
            THEN arch_canvas_data->'stickyNotes'
            ELSE '[]'::jsonb
        END,
        'meta',
        (
            CASE
                WHEN jsonb_typeof(arch_canvas_data->'meta') = 'object'
                THEN arch_canvas_data->'meta'
                ELSE '{}'::jsonb
            END
            || jsonb_build_object(
                'canvas',
                (
                    CASE
                        WHEN jsonb_typeof(arch_canvas_data->'meta'->'canvas') = 'object'
                        THEN arch_canvas_data->'meta'->'canvas'
                        ELSE '{}'::jsonb
                    END
                    || jsonb_build_object(
                        'zoom',
                        CASE
                            WHEN jsonb_typeof(arch_canvas_data->'meta'->'canvas'->'zoom') = 'number'
                            THEN arch_canvas_data->'meta'->'canvas'->'zoom'
                            ELSE '1'::jsonb
                        END,
                        'pan',
                        (
                            CASE
                                WHEN jsonb_typeof(arch_canvas_data->'meta'->'canvas'->'pan') = 'object'
                                THEN arch_canvas_data->'meta'->'canvas'->'pan'
                                ELSE '{}'::jsonb
                            END
                            || jsonb_build_object(
                                'x',
                                CASE
                                    WHEN jsonb_typeof(arch_canvas_data->'meta'->'canvas'->'pan'->'x') = 'number'
                                    THEN arch_canvas_data->'meta'->'canvas'->'pan'->'x'
                                    ELSE '0'::jsonb
                                END,
                                'y',
                                CASE
                                    WHEN jsonb_typeof(arch_canvas_data->'meta'->'canvas'->'pan'->'y') = 'number'
                                    THEN arch_canvas_data->'meta'->'canvas'->'pan'->'y'
                                    ELSE '0'::jsonb
                                END
                            )
                        )
                    )
                )
            )
        )
    );

ALTER TABLE projects
ALTER COLUMN arch_canvas_data SET DEFAULT
'{"nodes":[],"connections":{},"stickyNotes":[],"meta":{"canvas":{"zoom":1,"pan":{"x":0,"y":0}}}}'::jsonb;

-- migrate:down
ALTER TABLE projects
ALTER COLUMN arch_canvas_data SET DEFAULT '{}'::jsonb;
