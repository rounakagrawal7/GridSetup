#include "SGridCoreHUD.h"

#include "Brushes/SlateColorBrush.h"
#include "GridCoreGameMode.h"
#include "InputCoreTypes.h"
#include "SGridCoreMinimap.h"
#include "SWebBrowser.h"
#include "Styling/CoreStyle.h"
#include "Widgets/Input/SButton.h"
#include "Widgets/Input/SEditableTextBox.h"
#include "Widgets/Layout/SBorder.h"
#include "Widgets/Layout/SBox.h"
#include "Widgets/Layout/SScrollBox.h"
#include "Widgets/SBoxPanel.h"
#include "Widgets/SOverlay.h"
#include "Widgets/Text/STextBlock.h"

namespace
{
	const FLinearColor ColorText(0.78f, 0.95f, 0.87f, 1.0f);
	const FLinearColor ColorMuted(0.42f, 0.63f, 0.56f, 1.0f);
	const FLinearColor ColorGreen(0.3f, 1.0f, 0.66f, 1.0f);
	const FLinearColor ColorCyan(0.35f, 0.88f, 1.0f, 1.0f);
	const FLinearColor ColorAmber(1.0f, 0.72f, 0.34f, 1.0f);
	const FLinearColor ColorRed(1.0f, 0.38f, 0.46f, 1.0f);

	FSlateFontInfo Font(const TCHAR* Face, int32 Size)
	{
		return FCoreStyle::GetDefaultFontStyle(Face, Size);
	}

	FText Txt(const FString& Value)
	{
		return FText::FromString(Value);
	}
}

void SGridCoreHUD::Construct(const FArguments& InArgs)
{
	GameMode = InArgs._GameMode;

	PanelBrush = MakeShared<FSlateColorBrush>(FLinearColor(0.012f, 0.03f, 0.024f, 0.82f));
	PanelDarkBrush = MakeShared<FSlateColorBrush>(FLinearColor(0.006f, 0.016f, 0.012f, 0.9f));
	CardBrush = MakeShared<FSlateColorBrush>(FLinearColor(0.03f, 0.075f, 0.06f, 0.9f));
	ButtonBrush = MakeShared<FSlateColorBrush>(FLinearColor(0.05f, 0.12f, 0.095f, 0.95f));
	ButtonPrimaryBrush = MakeShared<FSlateColorBrush>(FLinearColor(0.08f, 0.28f, 0.2f, 0.95f));

	ChildSlot
	[
		SNew(SOverlay)

		// Brand / live status (top-left)
		+ SOverlay::Slot()
		.HAlign(HAlign_Left)
		.VAlign(VAlign_Top)
		.Padding(FMargin(22.0f, 18.0f, 0.0f, 0.0f))
		[
			SNew(SBorder)
			.BorderImage(PanelBrush.Get())
			.Padding(FMargin(18.0f, 13.0f))
			[
				SNew(SVerticalBox)
				+ SVerticalBox::Slot().AutoHeight()
				[
					SNew(STextBlock)
					.Text(Txt(TEXT("GRID CORE")))
					.Font(Font(TEXT("Bold"), 25))
					.ColorAndOpacity(FSlateColor(ColorGreen))
				]
				+ SVerticalBox::Slot().AutoHeight().Padding(FMargin(0.0f, 2.0f, 0.0f, 8.0f))
				[
					SNew(STextBlock)
					.Text(Txt(TEXT("NEON FRONTIER // OPEN-WORLD COMPANION")))
					.Font(Font(TEXT("Regular"), 8))
					.ColorAndOpacity(FSlateColor(ColorMuted))
				]
				+ SVerticalBox::Slot().AutoHeight()
				[
					SAssignNew(CoreStatusText, STextBlock)
					.Text(Txt(TEXT("CORE // IDLE")))
					.Font(Font(TEXT("Bold"), 10))
					.ColorAndOpacity(FSlateColor(ColorCyan))
				]
				+ SVerticalBox::Slot().AutoHeight().Padding(FMargin(0.0f, 3.0f, 0.0f, 0.0f))
				[
					SAssignNew(ConnectionText, STextBlock)
					.Text(Txt(TEXT("HOST // OFFLINE")))
					.Font(Font(TEXT("Regular"), 9))
					.ColorAndOpacity(FSlateColor(ColorAmber))
				]
			]
		]

		// Zone / navigation strip (top-center)
		+ SOverlay::Slot()
		.HAlign(HAlign_Center)
		.VAlign(VAlign_Top)
		.Padding(FMargin(0.0f, 18.0f, 0.0f, 0.0f))
		[
			SNew(SBox)
			.WidthOverride(480.0f)
			[
				SNew(SBorder)
				.BorderImage(PanelBrush.Get())
				.Padding(FMargin(16.0f, 10.0f))
				[
					SNew(SVerticalBox)
					+ SVerticalBox::Slot().AutoHeight()
					[
						SNew(SHorizontalBox)
						+ SHorizontalBox::Slot().FillWidth(1.0f).VAlign(VAlign_Center)
						[
							SAssignNew(ZoneText, STextBlock)
							.Text(Txt(TEXT("GRID CORE")))
							.Font(Font(TEXT("Bold"), 16))
							.ColorAndOpacity(FSlateColor(ColorGreen))
						]
						+ SHorizontalBox::Slot().AutoWidth().VAlign(VAlign_Center)
						[
							SAssignNew(ModeText, STextBlock)
							.Text(Txt(TEXT("FREE ROAM")))
							.Font(Font(TEXT("Bold"), 9))
							.ColorAndOpacity(FSlateColor(ColorCyan))
						]
					]
					+ SVerticalBox::Slot().AutoHeight().Padding(FMargin(0.0f, 1.0f, 0.0f, 0.0f))
					[
						SAssignNew(SubtitleText, STextBlock)
						.Text(Txt(TEXT("REACTOR DAIS // AVATAR LINK")))
						.Font(Font(TEXT("Regular"), 8))
						.ColorAndOpacity(FSlateColor(ColorMuted))
					]
					+ SVerticalBox::Slot().AutoHeight().Padding(FMargin(0.0f, 4.0f, 0.0f, 0.0f))
					[
						SAssignNew(CoordsText, STextBlock)
						.Text(Txt(TEXT("X +0 m   Y -22 m   ALT 3.4 m   HDG 90")))
						.Font(Font(TEXT("Regular"), 9))
						.ColorAndOpacity(FSlateColor(ColorText))
					]
					+ SVerticalBox::Slot().AutoHeight().Padding(FMargin(0.0f, 4.0f, 0.0f, 0.0f))
					[
						SNew(STextBlock)
						.Text(Txt(TEXT("WASD MOVE  //  RMB DRAG LOOK  //  SHIFT BOOST  //  WHEEL ALTITUDE  //  V CINEMATIC  //  R RECALL")))
						.Font(Font(TEXT("Regular"), 7))
						.ColorAndOpacity(FSlateColor(ColorMuted))
					]
				]
			]
		]

		// Connect panel (top-right)
		+ SOverlay::Slot()
		.HAlign(HAlign_Right)
		.VAlign(VAlign_Top)
		.Padding(FMargin(0.0f, 18.0f, 22.0f, 0.0f))
		[
			SNew(SBox)
			.WidthOverride(300.0f)
			[
				SNew(SBorder)
				.BorderImage(PanelBrush.Get())
				.Padding(FMargin(15.0f, 12.0f))
				[
					SNew(SVerticalBox)
					+ SVerticalBox::Slot().AutoHeight()
					[
						SNew(STextBlock)
						.Text(Txt(TEXT("HOST LINK // GRID API")))
						.Font(Font(TEXT("Bold"), 11))
						.ColorAndOpacity(FSlateColor(ColorGreen))
					]
					+ SVerticalBox::Slot().AutoHeight().Padding(FMargin(0.0f, 8.0f, 0.0f, 3.0f))
					[
						SNew(STextBlock)
						.Text(Txt(TEXT("HOST URL")))
						.Font(Font(TEXT("Regular"), 8))
						.ColorAndOpacity(FSlateColor(ColorMuted))
					]
					+ SVerticalBox::Slot().AutoHeight()
					[
						SAssignNew(HostInput, SEditableTextBox)
						.Text(Txt(TEXT("http://127.0.0.1:8771")))
						.HintText(Txt(TEXT("http://127.0.0.1:8771")))
					]
					+ SVerticalBox::Slot().AutoHeight().Padding(FMargin(0.0f, 7.0f, 0.0f, 3.0f))
					[
						SNew(STextBlock)
						.Text(Txt(TEXT("PAIRING CODE OR API TOKEN (OPTIONAL LOCALLY)")))
						.Font(Font(TEXT("Regular"), 8))
						.ColorAndOpacity(FSlateColor(ColorMuted))
					]
					+ SVerticalBox::Slot().AutoHeight()
					[
						SAssignNew(CredentialInput, SEditableTextBox)
						.HintText(Txt(TEXT("Pairing code or run/api_token value")))
						.IsPassword(true)
					]
					+ SVerticalBox::Slot().AutoHeight().Padding(FMargin(0.0f, 8.0f, 0.0f, 0.0f))
					[
						SNew(SButton)
						.ButtonColorAndOpacity(FSlateColor(FLinearColor::White))
						.ContentPadding(FMargin(11.0f, 5.0f))
						.OnClicked(FOnClicked::CreateSP(this, &SGridCoreHUD::OnConnectClicked))
						[
							SNew(STextBlock)
							.Text(Txt(TEXT("CONNECT TO GRID")))
							.Font(Font(TEXT("Bold"), 9))
							.ColorAndOpacity(FSlateColor(ColorGreen))
						]
					]
					+ SVerticalBox::Slot().AutoHeight().Padding(FMargin(0.0f, 7.0f, 0.0f, 0.0f))
					[
						SAssignNew(ErrorText, STextBlock)
						.Text(Txt(TEXT("")))
						.Font(Font(TEXT("Regular"), 9))
						.ColorAndOpacity(FSlateColor(ColorAmber))
						.AutoWrapText(true)
						.WrapTextAt(276.0f)
					]
					+ SVerticalBox::Slot().AutoHeight().Padding(FMargin(0.0f, 5.0f, 0.0f, 0.0f))
					[
						SNew(STextBlock)
						.Text(Txt(TEXT("Tip: leave blank to auto-load run/api_token from this checkout, or paste a pairing code.")))
						.Font(Font(TEXT("Regular"), 8))
						.ColorAndOpacity(FSlateColor(ColorMuted))
						.AutoWrapText(true)
						.WrapTextAt(276.0f)
					]
				]
			]
		]

		// Command panel (bottom-left)
		+ SOverlay::Slot()
		.HAlign(HAlign_Left)
		.VAlign(VAlign_Bottom)
		.Padding(FMargin(22.0f, 0.0f, 0.0f, 20.0f))
		[
			SNew(SBox)
			.WidthOverride(536.0f)
			[
				SNew(SBorder)
				.BorderImage(PanelBrush.Get())
				.Padding(FMargin(15.0f, 12.0f))
				[
					SNew(SVerticalBox)
					+ SVerticalBox::Slot().AutoHeight()
					[
						SNew(SHorizontalBox)
						+ SHorizontalBox::Slot().FillWidth(1.0f).VAlign(VAlign_Center)
						[
							SNew(STextBlock)
							.Text(Txt(TEXT("COMMAND PANEL // DIRECTIVE CHANNEL")))
							.Font(Font(TEXT("Bold"), 10))
							.ColorAndOpacity(FSlateColor(ColorGreen))
						]
						+ SHorizontalBox::Slot().AutoWidth().Padding(FMargin(6.0f, 0.0f, 0.0f, 0.0f))
						[
							SNew(SButton)
							.ButtonColorAndOpacity(FSlateColor(FLinearColor::White))
							.ContentPadding(FMargin(8.0f, 4.0f))
							.OnClicked(FOnClicked::CreateSP(this, &SGridCoreHUD::OnVoiceClicked))
							[
								SAssignNew(VoiceButtonText, STextBlock)
								.Text(Txt(TEXT("VOICE: ON")))
								.Font(Font(TEXT("Regular"), 8))
								.ColorAndOpacity(FSlateColor(ColorCyan))
							]
						]
						+ SHorizontalBox::Slot().AutoWidth().Padding(FMargin(5.0f, 0.0f, 0.0f, 0.0f))
						[
							SNew(SButton)
							.ButtonColorAndOpacity(FSlateColor(FLinearColor::White))
							.ContentPadding(FMargin(8.0f, 4.0f))
							.OnClicked(FOnClicked::CreateSP(this, &SGridCoreHUD::OnDeckClicked))
							[
								SAssignNew(DeckButtonText, STextBlock)
								.Text(Txt(TEXT("COMMAND DECK / VOICE")))
								.Font(Font(TEXT("Regular"), 8))
								.ColorAndOpacity(FSlateColor(ColorGreen))
							]
						]
					]
					+ SVerticalBox::Slot().AutoHeight().Padding(FMargin(0.0f, 8.0f, 0.0f, 7.0f))
					[
						SNew(SBox)
						.HeightOverride(168.0f)
						[
							SAssignNew(ChatScroll, SScrollBox)
							.ScrollBarVisibility(EVisibility::Visible)
							+ SScrollBox::Slot()
							[
								SAssignNew(ChatText, STextBlock)
								.Text(Txt(TEXT("GRID CORE // NEON FRONTIER\nConnect to your local GRID host to begin.")))
								.Font(Font(TEXT("Regular"), 10))
								.ColorAndOpacity(FSlateColor(ColorText))
								.AutoWrapText(true)
								.WrapTextAt(500.0f)
							]
						]
					]
					+ SVerticalBox::Slot().AutoHeight()
					[
						SNew(SHorizontalBox)
						+ SHorizontalBox::Slot().FillWidth(1.0f).VAlign(VAlign_Fill)
						[
							SAssignNew(CommandInput, SEditableTextBox)
							.HintText(Txt(TEXT("Directive for GRID... (/help for commands)")))
							.OnTextCommitted(FOnTextCommitted::CreateSP(this, &SGridCoreHUD::OnCommandCommitted))
						]
						+ SHorizontalBox::Slot().AutoWidth().Padding(FMargin(6.0f, 0.0f, 0.0f, 0.0f))
						[
							SNew(SButton)
							.ButtonColorAndOpacity(FSlateColor(FLinearColor::White))
							.ContentPadding(FMargin(14.0f, 5.0f))
							.OnClicked(FOnClicked::CreateSP(this, &SGridCoreHUD::OnSendClicked))
							[
								SNew(STextBlock)
								.Text(Txt(TEXT("SEND")))
								.Font(Font(TEXT("Bold"), 9))
								.ColorAndOpacity(FSlateColor(ColorGreen))
							]
						]
					]
					+ SVerticalBox::Slot().AutoHeight().Padding(FMargin(0.0f, 6.0f, 0.0f, 0.0f))
					[
						SNew(STextBlock)
						.Text(Txt(TEXT("Enter sends  //  /help for commands  //  click the world, then WASD to roam")))
						.Font(Font(TEXT("Regular"), 8))
						.ColorAndOpacity(FSlateColor(ColorMuted))
					]
				]
			]
		]

		// Sector minimap (bottom-right, hidden while the command deck is open)
		+ SOverlay::Slot()
		.HAlign(HAlign_Right)
		.VAlign(VAlign_Bottom)
		.Padding(FMargin(0.0f, 0.0f, 22.0f, 20.0f))
		[
			SAssignNew(MinimapBox, SBox)
			.WidthOverride(202.0f)
			[
				SNew(SBorder)
				.BorderImage(PanelDarkBrush.Get())
				.Padding(FMargin(8.0f, 6.0f, 8.0f, 8.0f))
				[
					SNew(SVerticalBox)
					+ SVerticalBox::Slot().AutoHeight().Padding(FMargin(1.0f, 0.0f, 1.0f, 3.0f))
					[
						SNew(STextBlock)
						.Text(Txt(TEXT("SECTOR MAP // 720M")))
						.Font(Font(TEXT("Bold"), 7))
						.ColorAndOpacity(FSlateColor(ColorMuted))
					]
					+ SVerticalBox::Slot().AutoHeight()
					[
						SAssignNew(MinimapWidget, SGridCoreMinimap).GameMode(GameMode.Get())
					]
				]
			]
		]

		// Embedded Command Deck / voice browser panel (right side)
		+ SOverlay::Slot()
		.HAlign(HAlign_Right)
		.VAlign(VAlign_Fill)
		.Padding(FMargin(0.0f, 200.0f, 22.0f, 20.0f))
		[
			SAssignNew(DeckContainer, SBox)
			.WidthOverride(690.0f)
			[
				SNew(SBorder)
				.BorderImage(PanelDarkBrush.Get())
				.Padding(FMargin(10.0f))
				[
					SNew(SVerticalBox)
					+ SVerticalBox::Slot().AutoHeight().Padding(FMargin(2.0f, 0.0f, 2.0f, 7.0f))
					[
						SNew(SHorizontalBox)
						+ SHorizontalBox::Slot().FillWidth(1.0f).VAlign(VAlign_Center)
						[
							SNew(STextBlock)
							.Text(Txt(TEXT("COMMAND DECK // SETTINGS + VOICE + WAKE WORD")))
							.Font(Font(TEXT("Bold"), 10))
							.ColorAndOpacity(FSlateColor(ColorGreen))
						]
						+ SHorizontalBox::Slot().AutoWidth()
						[
							SNew(SButton)
							.ButtonColorAndOpacity(FSlateColor(FLinearColor::White))
							.ContentPadding(FMargin(9.0f, 3.0f))
							.OnClicked(FOnClicked::CreateSP(this, &SGridCoreHUD::OnCloseDeckClicked))
							[
								SNew(STextBlock)
								.Text(Txt(TEXT("HIDE")))
								.Font(Font(TEXT("Regular"), 8))
								.ColorAndOpacity(FSlateColor(ColorAmber))
							]
						]
					]
					+ SVerticalBox::Slot().FillHeight(1.0f)
					[
						SAssignNew(WebBrowserWidget, SWebBrowser)
						.InitialURL(TEXT("http://127.0.0.1:8771/"))
						.ShowControls(false)
						.ShowAddressBar(false)
						.SupportsTransparency(false)
						.OnLoadCompleted(FSimpleDelegate::CreateSP(this, &SGridCoreHUD::OnWebLoadCompleted))
					]
				]
			]
		]
	];

	if (DeckContainer.IsValid())
	{
		DeckContainer->SetVisibility(EVisibility::Collapsed);
	}
}

void SGridCoreHUD::SetConnectionStatus(const FString& Text, bool bOnline)
{
	if (ConnectionText.IsValid())
	{
		ConnectionText->SetText(Txt(Text));
		ConnectionText->SetColorAndOpacity(FSlateColor(bOnline ? ColorGreen : ColorAmber));
	}
}

void SGridCoreHUD::SetCoreStatus(const FString& Text)
{
	if (CoreStatusText.IsValid())
	{
		CoreStatusText->SetText(Txt(Text));
		FLinearColor Color = ColorCyan;
		if (Text.Contains(TEXT("THINKING")))
		{
			Color = ColorAmber;
		}
		else if (Text.Contains(TEXT("SPEAKING")))
		{
			Color = FLinearColor(0.55f, 1.0f, 0.95f);
		}
		else if (Text.Contains(TEXT("ERROR")))
		{
			Color = ColorRed;
		}
		CoreStatusText->SetColorAndOpacity(FSlateColor(Color));
	}
}

void SGridCoreHUD::SetChatLog(const FString& Text)
{
	if (ChatText.IsValid())
	{
		ChatText->SetText(Txt(Text));
	}
	if (ChatScroll.IsValid())
	{
		ChatScroll->ScrollToEnd();
	}
}

void SGridCoreHUD::SetError(const FString& Text)
{
	if (ErrorText.IsValid())
	{
		ErrorText->SetText(Txt(Text));
	}
}

void SGridCoreHUD::SetVoiceEnabled(bool bEnabled)
{
	if (VoiceButtonText.IsValid())
	{
		VoiceButtonText->SetText(Txt(bEnabled ? TEXT("VOICE: ON") : TEXT("VOICE: OFF")));
		VoiceButtonText->SetColorAndOpacity(FSlateColor(bEnabled ? ColorCyan : ColorMuted));
	}
}

void SGridCoreHUD::SetDeckVisible(bool bVisible)
{
	bDeckVisible = bVisible;
	if (DeckContainer.IsValid())
	{
		DeckContainer->SetVisibility(bVisible ? EVisibility::Visible : EVisibility::Collapsed);
	}
	if (MinimapBox.IsValid())
	{
		MinimapBox->SetVisibility(bVisible ? EVisibility::Collapsed : EVisibility::Visible);
	}
	if (DeckButtonText.IsValid())
	{
		DeckButtonText->SetText(Txt(bVisible ? TEXT("HIDE COMMAND DECK") : TEXT("COMMAND DECK / VOICE")));
	}
	if (bVisible && WebBrowserWidget.IsValid() && GameMode.IsValid())
	{
		bDeckLoginAttempted = false;
		bWebLoaded = false;
		WebBrowserWidget->LoadURL(GameMode->GetHostUrl() + TEXT("/"));
	}
}

void SGridCoreHUD::SetNavInfo(const FString& Zone, const FString& Subtitle, const FString& Mode, const FString& Coords, bool bCinematic)
{
	if (ZoneText.IsValid())
	{
		ZoneText->SetText(Txt(Zone));
	}
	if (SubtitleText.IsValid())
	{
		SubtitleText->SetText(Txt(Subtitle));
	}
	if (ModeText.IsValid())
	{
		ModeText->SetText(Txt(Mode));
		ModeText->SetColorAndOpacity(FSlateColor(bCinematic ? ColorAmber : ColorCyan));
	}
	if (CoordsText.IsValid())
	{
		CoordsText->SetText(Txt(Coords));
	}
	if (MinimapWidget.IsValid())
	{
		MinimapWidget->Invalidate(EInvalidateWidgetReason::Paint);
	}
}

void SGridCoreHUD::TryDeckLogin(const FString& InPairCode)
{
	PendingPairCode = InPairCode;
	if (bDeckVisible && bWebLoaded && !bDeckLoginAttempted && !PendingPairCode.IsEmpty())
	{
		ExecuteDeckLogin();
	}
}

void SGridCoreHUD::LoadDeckURL(const FString& Url)
{
	if (WebBrowserWidget.IsValid())
	{
		bWebLoaded = false;
		WebBrowserWidget->LoadURL(Url);
	}
}

FReply SGridCoreHUD::OnConnectClicked()
{
	if (AGridCoreGameMode* Mode = GameMode.Get())
	{
		const FString Url = HostInput.IsValid() ? HostInput->GetText().ToString() : FString();
		const FString Credential = CredentialInput.IsValid() ? CredentialInput->GetText().ToString() : FString();
		Mode->ConnectToHost(Url, Credential);
	}
	return FReply::Handled();
}

FReply SGridCoreHUD::OnSendClicked()
{
	if (AGridCoreGameMode* Mode = GameMode.Get())
	{
		if (CommandInput.IsValid())
		{
			const FString Text = CommandInput->GetText().ToString().TrimStartAndEnd();
			if (!Text.IsEmpty())
			{
				CommandInput->SetText(FText::GetEmpty());
				Mode->SendPromptFromHud(Text);
			}
		}
	}
	return FReply::Handled();
}

void SGridCoreHUD::OnCommandCommitted(const FText& Text, ETextCommit::Type CommitType)
{
	if (CommitType == ETextCommit::OnEnter)
	{
		if (AGridCoreGameMode* Mode = GameMode.Get())
		{
			const FString Clean = Text.ToString().TrimStartAndEnd();
			if (!Clean.IsEmpty())
			{
				if (CommandInput.IsValid())
				{
					CommandInput->SetText(FText::GetEmpty());
				}
				Mode->SendPromptFromHud(Clean);
			}
		}
	}
}

FReply SGridCoreHUD::OnVoiceClicked()
{
	if (AGridCoreGameMode* Mode = GameMode.Get())
	{
		Mode->ToggleVoice();
	}
	return FReply::Handled();
}

FReply SGridCoreHUD::OnDeckClicked()
{
	if (AGridCoreGameMode* Mode = GameMode.Get())
	{
		Mode->ToggleDeck();
	}
	return FReply::Handled();
}

FReply SGridCoreHUD::OnCloseDeckClicked()
{
	if (AGridCoreGameMode* Mode = GameMode.Get())
	{
		if (Mode->IsDeckOpen())
		{
			Mode->ToggleDeck();
		}
	}
	return FReply::Handled();
}

void SGridCoreHUD::OnWebLoadCompleted()
{
	bWebLoaded = true;
	if (bDeckVisible && !bDeckLoginAttempted && !PendingPairCode.IsEmpty())
	{
		ExecuteDeckLogin();
	}
}

void SGridCoreHUD::ExecuteDeckLogin()
{
	if (bDeckLoginAttempted || PendingPairCode.IsEmpty() || !WebBrowserWidget.IsValid())
	{
		return;
	}
	FString SafeCode = PendingPairCode;
	SafeCode.ReplaceInline(TEXT("'"), TEXT(""));
	SafeCode.ReplaceInline(TEXT("\""), TEXT(""));
	const FString Script = FString::Printf(
		TEXT("(async()=>{try{const r=await fetch('/api/v1/web/session',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({code:'%s'})});if(r.ok){location.reload();}}catch(e){}})()"),
		*SafeCode);
	WebBrowserWidget->ExecuteJavascript(Script);
	bDeckLoginAttempted = true;
}

FReply SGridCoreHUD::OnKeyDown(const FGeometry& MyGeometry, const FKeyEvent& InKeyEvent)
{
	if (AGridCoreGameMode* Mode = GameMode.Get())
	{
		const FKey Key = InKeyEvent.GetKey();
		if (Key == EKeys::W || Key == EKeys::Up)
		{
			Mode->SetMoveKey(EGridCoreMoveKey::Forward, true);
			return FReply::Handled();
		}
		if (Key == EKeys::S || Key == EKeys::Down)
		{
			Mode->SetMoveKey(EGridCoreMoveKey::Back, true);
			return FReply::Handled();
		}
		if (Key == EKeys::A || Key == EKeys::Left)
		{
			Mode->SetMoveKey(EGridCoreMoveKey::Left, true);
			return FReply::Handled();
		}
		if (Key == EKeys::D || Key == EKeys::Right)
		{
			Mode->SetMoveKey(EGridCoreMoveKey::Right, true);
			return FReply::Handled();
		}
		if (Key == EKeys::LeftShift || Key == EKeys::RightShift)
		{
			Mode->SetMoveKey(EGridCoreMoveKey::Boost, true);
			return FReply::Handled();
		}
		if (Key == EKeys::V)
		{
			Mode->ToggleCinematic();
			return FReply::Handled();
		}
		if (Key == EKeys::R)
		{
			Mode->RecallToCore();
			return FReply::Handled();
		}
		if (Key == EKeys::Escape)
		{
			return FReply::Handled().SetUserFocus(SharedThis(this), EFocusCause::Mouse);
		}
	}
	return FReply::Unhandled();
}

FReply SGridCoreHUD::OnKeyUp(const FGeometry& MyGeometry, const FKeyEvent& InKeyEvent)
{
	if (AGridCoreGameMode* Mode = GameMode.Get())
	{
		const FKey Key = InKeyEvent.GetKey();
		if (Key == EKeys::W || Key == EKeys::Up)
		{
			Mode->SetMoveKey(EGridCoreMoveKey::Forward, false);
			return FReply::Handled();
		}
		if (Key == EKeys::S || Key == EKeys::Down)
		{
			Mode->SetMoveKey(EGridCoreMoveKey::Back, false);
			return FReply::Handled();
		}
		if (Key == EKeys::A || Key == EKeys::Left)
		{
			Mode->SetMoveKey(EGridCoreMoveKey::Left, false);
			return FReply::Handled();
		}
		if (Key == EKeys::D || Key == EKeys::Right)
		{
			Mode->SetMoveKey(EGridCoreMoveKey::Right, false);
			return FReply::Handled();
		}
		if (Key == EKeys::LeftShift || Key == EKeys::RightShift)
		{
			Mode->SetMoveKey(EGridCoreMoveKey::Boost, false);
			return FReply::Handled();
		}
	}
	return FReply::Unhandled();
}

FReply SGridCoreHUD::OnMouseButtonDown(const FGeometry& MyGeometry, const FPointerEvent& MouseEvent)
{
	if (MouseEvent.GetEffectingButton() == EKeys::RightMouseButton)
	{
		bLooking = true;
		return FReply::Handled().CaptureMouse(SharedThis(this)).SetUserFocus(SharedThis(this), EFocusCause::Mouse);
	}
	if (MouseEvent.GetEffectingButton() == EKeys::LeftMouseButton)
	{
		// Clicking empty space returns keyboard focus so WASD drives the rover camera.
		return FReply::Handled().SetUserFocus(SharedThis(this), EFocusCause::Mouse);
	}
	return FReply::Unhandled();
}

FReply SGridCoreHUD::OnMouseButtonUp(const FGeometry& MyGeometry, const FPointerEvent& MouseEvent)
{
	if (MouseEvent.GetEffectingButton() == EKeys::RightMouseButton)
	{
		bLooking = false;
		return FReply::Handled().ReleaseMouseCapture();
	}
	return FReply::Unhandled();
}

FReply SGridCoreHUD::OnMouseMove(const FGeometry& MyGeometry, const FPointerEvent& MouseEvent)
{
	if (bLooking && GameMode.IsValid())
	{
		const FVector2D Delta = MouseEvent.GetCursorDelta();
		GameMode->AddLookInput(
			static_cast<float>(Delta.X) * LookSensitivity,
			static_cast<float>(-Delta.Y) * LookSensitivity);
		return FReply::Handled();
	}
	return FReply::Unhandled();
}

FReply SGridCoreHUD::OnMouseWheel(const FGeometry& MyGeometry, const FPointerEvent& MouseEvent)
{
	if (AGridCoreGameMode* Mode = GameMode.Get())
	{
		Mode->AdjustAltitude(MouseEvent.GetWheelDelta() * 1.5f);
		return FReply::Handled();
	}
	return FReply::Unhandled();
}
